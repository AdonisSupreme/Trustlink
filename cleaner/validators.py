"""
Data validation and schema enforcement functions.
"""
import polars as pl
from typing import Dict, List, Tuple, Optional
from dataclasses import dataclass
from pathlib import Path
import hashlib
from datetime import datetime

from config import REQUIRED_COLUMNS, VALID_CURRENCIES, VALID_PRODUCT_CODES, BRANCH_CODE
from logging import logger

@dataclass
class ValidationResult:
    """Container for validation results."""
    is_valid: bool
    errors: List[str]
    warnings: List[str]
    stats: Dict[str, any]
    
    def __str__(self) -> str:
        if self.is_valid:
            return f"✓ Validation PASSED with {len(self.warnings)} warnings"
        else:
            return f"✗ Validation FAILED with {len(self.errors)} errors, {len(self.warnings)} warnings"

class SchemaValidator:
    """Validates DataFrame schema and data integrity."""
    
    @staticmethod
    def validate_schema(df: pl.DataFrame) -> ValidationResult:
        """
        Validate DataFrame schema and basic structure.
        
        Args:
            df: DataFrame to validate
            
        Returns:
            ValidationResult with findings
        """
        errors = []
        warnings = []
        stats = {"total_rows": len(df), "total_columns": len(df.columns)}
        
        # Check column count
        if len(df.columns) != len(REQUIRED_COLUMNS):
            errors.append(f"Invalid column count: expected {len(REQUIRED_COLUMNS)}, got {len(df.columns)}")
        
        # Check required columns exist
        missing_columns = set(REQUIRED_COLUMNS) - set(df.columns)
        if missing_columns:
            errors.append(f"Missing required columns: {missing_columns}")
        
        # Check column order (warning only)
        if list(df.columns) != REQUIRED_COLUMNS:
            warnings.append(f"Column order mismatch. Expected: {REQUIRED_COLUMNS}")
        
        return ValidationResult(
            is_valid=len(errors) == 0,
            errors=errors,
            warnings=warnings,
            stats=stats
        )
    
    @staticmethod
    def validate_data(df: pl.DataFrame) -> ValidationResult:
        """
        Validate data integrity and business rules.
        
        Args:
            df: DataFrame to validate
            
        Returns:
            ValidationResult with findings
        """
        errors = []
        warnings = []
        stats = {"total_rows": len(df)}
        
        try:
            # Check for null values in critical columns
            null_counts = {}
            for col in ["ACCOUNT_NUMBER", "ACCOUNT_NAME", "CURRENCY_CODE"]:
                if col in df.columns:
                    null_count = df[col].null_count()
                    if null_count > 0:
                        errors.append(f"Column '{col}' has {null_count} null values")
                        null_counts[col] = null_count
            
            # Validate branch codes (vectorized)
            if "BRANCH_CODE" in df.columns:
                invalid_branch = df.filter(pl.col("BRANCH_CODE") != BRANCH_CODE)
                if len(invalid_branch) > 0:
                    errors.append(f"Found {len(invalid_branch)} rows with invalid branch code (not {BRANCH_CODE})")
                    stats["invalid_branch_rows"] = len(invalid_branch)
            
            # Validate currency codes (vectorized)
            if "CURRENCY_CODE" in df.columns:
                invalid_currency = df.filter(~pl.col("CURRENCY_CODE").is_in(list(VALID_CURRENCIES)))
                if len(invalid_currency) > 0:
                    errors.append(f"Found {len(invalid_currency)} rows with invalid currency code")
                    stats["invalid_currency_rows"] = len(invalid_currency)
            
            # Validate product codes (vectorized)
            if "ACNTS_PROD_CODE" in df.columns:
                invalid_product = df.filter(~pl.col("ACNTS_PROD_CODE").is_in(list(VALID_PRODUCT_CODES)))
                if len(invalid_product) > 0:
                    errors.append(f"Found {len(invalid_product)} rows with invalid product code")
                    stats["invalid_product_rows"] = len(invalid_product)
            
            # Check for duplicate account numbers (vectorized)
            if "ACCOUNT_NUMBER" in df.columns:
                duplicates = df.group_by("ACCOUNT_NUMBER").agg(pl.count().alias("count")).filter(pl.col("count") > 1)
                if len(duplicates) > 0:
                    warnings.append(f"Found {len(duplicates)} duplicate account numbers")
                    stats["duplicate_accounts"] = len(duplicates)
            
            # Validate account number format (vectorized)
            if "ACCOUNT_NUMBER" in df.columns:
                # Check length
                invalid_length = df.filter(
                    (pl.col("ACCOUNT_NUMBER").str.len_chars() < 4) | 
                    (pl.col("ACCOUNT_NUMBER").str.len_chars() > 32)
                )
                if len(invalid_length) > 0:
                    warnings.append(f"Found {len(invalid_length)} account numbers with invalid length")
                    stats["invalid_length_accounts"] = len(invalid_length)
            
            # Check for suspicious patterns in names (vectorized)
            if "ACCOUNT_NAME" in df.columns:
                suspicious_names = df.filter(pl.col("ACCOUNT_NAME").str.contains(r'\d{10,}'))
                if len(suspicious_names) > 0:
                    warnings.append(f"Found {len(suspicious_names)} names with suspicious patterns (possible phone numbers)")
                    stats["suspicious_names"] = len(suspicious_names)
            
            # Calculate statistics
            if "CURRENCY_CODE" in df.columns:
                currency_stats = df.group_by("CURRENCY_CODE").agg(pl.count().alias("count"))
                stats["currency_distribution"] = currency_stats.to_dicts()
            
            if "ACNTS_PROD_CODE" in df.columns:
                product_stats = df.group_by("ACNTS_PROD_CODE").agg(pl.count().alias("count"))
                stats["product_distribution"] = product_stats.to_dicts()
            
        except Exception as e:
            errors.append(f"Validation error: {str(e)}")
        
        return ValidationResult(
            is_valid=len(errors) == 0,
            errors=errors,
            warnings=warnings,
            stats=stats
        )
    
    @staticmethod
    def comprehensive_validation(df: pl.DataFrame) -> ValidationResult:
        """
        Perform comprehensive validation including schema and data.
        
        Args:
            df: DataFrame to validate
            
        Returns:
            Combined ValidationResult
        """
        # Schema validation
        schema_result = SchemaValidator.validate_schema(df)
        
        # Data validation
        data_result = SchemaValidator.validate_data(df)
        
        # Combine results
        combined_result = ValidationResult(
            is_valid=schema_result.is_valid and data_result.is_valid,
            errors=schema_result.errors + data_result.errors,
            warnings=schema_result.warnings + data_result.warnings,
            stats={**schema_result.stats, **data_result.stats}
        )
        
        return combined_result

class OutputValidator:
    """Validates output files and ensures data integrity."""
    
    @staticmethod
    def generate_integrity_report(df: pl.DataFrame, output_path: Path) -> Path:
        """
        Generate a comprehensive data integrity report.
        
        Args:
            df: Final DataFrame
            output_path: Path where output was saved
            
        Returns:
            Path to the generated report
        """
        report_path = output_path.with_suffix('.integrity_report.txt')
        
        report_lines = [
            f"Data Integrity Report - {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
            f"Output file: {output_path.name}",
            f"Generated at: {datetime.now().isoformat()}",
            "",
            "=" * 60,
            "SUMMARY STATISTICS",
            "=" * 60,
            f"Total rows: {len(df):,}",
            f"Total columns: {len(df.columns)}",
            f"Total size (approx): {len(df) * len(df.columns) * 50:,} bytes",
            "",
        ]
        
        # Column statistics
        report_lines.extend([
            "=" * 60,
            "COLUMN STATISTICS",
            "=" * 60,
        ])
        
        for col in df.columns:
            col_stats = [
                f"Column: {col}",
                f"  Type: {df[col].dtype}",
                f"  Non-null: {df[col].null_count()} null values",
                f"  Unique values: {df[col].n_unique()}",
            ]
            
            # Add sample values for string columns
            if df[col].dtype == pl.Utf8 and len(df) > 0:
                sample = df[col][0]
                if sample is not None:
                    col_stats.append(f"  Sample: '{str(sample)[:50]}'")
            
            report_lines.extend(col_stats)
        
        # Currency distribution
        if "CURRENCY_CODE" in df.columns:
            report_lines.extend([
                "",
                "=" * 60,
                "CURRENCY DISTRIBUTION",
                "=" * 60,
            ])
            
            currency_stats = df.group_by("CURRENCY_CODE").agg(pl.count().alias("count"))
            for row in currency_stats.iter_rows():
                currency, count = row
                percentage = (count / len(df)) * 100
                report_lines.append(f"{currency}: {count:,} rows ({percentage:.1f}%)")
        
        # Product code distribution
        if "ACNTS_PROD_CODE" in df.columns:
            report_lines.extend([
                "",
                "=" * 60,
                "PRODUCT CODE DISTRIBUTION",
                "=" * 60,
            ])
            
            product_stats = df.group_by("ACNTS_PROD_CODE").agg(pl.count().alias("count"))
            for row in product_stats.iter_rows():
                product_code, count = row
                report_lines.append(f"Product {product_code}: {count:,} rows")
        
        # Data hash for change detection
        report_lines.extend([
            "",
            "=" * 60,
            "DATA HASH (for change detection)",
            "=" * 60,
        ])
        
        # Create a stable hash of the data
        try:
            # Convert to CSV string for hashing
            csv_string = df.write_csv()
            data_hash = hashlib.sha256(csv_string.encode('utf-8')).hexdigest()[:32]
            report_lines.append(f"SHA-256: {data_hash}")
        except Exception as e:
            report_lines.append(f"Hash generation failed: {str(e)}")
        
        # Write report
        report_path.write_text('\n'.join(report_lines), encoding='utf-8')
        
        logger.info(f"Integrity report saved to: {report_path}")
        return report_path
    
    @staticmethod
    def validate_output_file(output_path: Path) -> bool:
        """
        Validate that the output file exists and has content.
        
        Args:
            output_path: Path to output file
            
        Returns:
            True if file is valid
        """
        if not output_path.exists():
            logger.error(f"Output file does not exist: {output_path}")
            return False
        
        file_size = output_path.stat().st_size
        if file_size == 0:
            logger.error(f"Output file is empty: {output_path}")
            return False
        
        logger.info(f"Output file validated: {output_path} ({file_size:,} bytes)")
        return True