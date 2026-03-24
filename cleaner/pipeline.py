"""
Main pipeline orchestration - loads, cleans, merges, and saves data.
"""
import polars as pl
from pathlib import Path
from typing import Optional, Dict, Any
from tqdm import tqdm
import tempfile
import shutil

from config import Config
from logging import logger
from transformers import TrustlinkTransformer, DigipayTransformer
from validators import SchemaValidator, OutputValidator
from sanitizers import VectorizedSanitizer

class DataPipeline:
    """
    High-performance data pipeline using Polars.
    Optimized for 8GB RAM and 12 logical cores.
    """
    
    def __init__(self, config: Config):
        """
        Initialize pipeline with configuration.
        
        Args:
            config: Pipeline configuration
        """
        self.config = config
        self.results = {
            "trustlink": None,
            "usd": None,
            "zwg": None,
            "combined": None,
            "validation": None
        }
        
        # Set verbose mode
        logger.set_verbose(config.verbose)
        
        logger.info("=" * 60)
        logger.info("INITIALIZING HIGH-PERFORMANCE DATA PIPELINE")
        logger.info("=" * 60)
        logger.info(f"Configuration: {config.to_dict()}")
    
    def run(self) -> bool:
        """
        Execute the complete data pipeline.
        
        Returns:
            True if pipeline succeeded, False otherwise
        """
        try:
            # Step 1: Validate input files
            self._validate_inputs()
            
            # Step 2: Transform all datasets
            self._transform_datasets()
            
            # Step 3: Merge datasets
            self._merge_datasets()
            
            # Step 4: Perform final validation
            self._validate_final_output()
            
            # Step 5: Save output (unless dry-run)
            if not self.config.dry_run:
                self._save_output()
            
            # Step 6: Generate reports
            self._generate_reports()
            
            logger.success("=" * 60)
            logger.success("PIPELINE COMPLETED SUCCESSFULLY")
            logger.success("=" * 60)
            
            return True
            
        except Exception as e:
            logger.error(f"Pipeline failed: {str(e)}")
            logger.error("Check log file for details")
            raise
    
    def _validate_inputs(self) -> None:
        """Validate that all required input files exist."""
        logger.stage_start("Input Validation")
        
        required_files = []
        if not self.config.skip_trustlink:
            required_files.append(("TRUSTLINK", self.config.trustlink_path))
        
        required_files.extend([
            ("USD_DIGIPAY", self.config.usd_path),
            ("ZWG_DIGIPAY", self.config.zwg_path)
        ])
        
        missing_files = []
        for name, path in required_files:
            if not path.exists():
                missing_files.append(f"{name}: {path}")
        
        if missing_files:
            error_msg = f"Missing required files:\n" + "\n".join(missing_files)
            logger.error(error_msg)
            raise FileNotFoundError(error_msg)
        
        logger.stage_complete("Input Validation")
        logger.info(f"All required files found ({len(required_files)} files)")
    
    def _transform_datasets(self) -> None:
        """Transform all datasets in parallel where possible."""
        logger.stage_start("Dataset Transformation")
        
        # Transform TRUSTLINK (single-threaded, usually smaller)
        self.results["trustlink"] = TrustlinkTransformer.transform(
            self.config.trustlink_path,
            self.config.skip_trustlink
        )
        
        # Transform DIGIPAY files in parallel
        digipay_files = {
            "USD": self.config.usd_path,
            "ZWG": self.config.zwg_path
        }
        
        digipay_results = DigipayTransformer.transform_batch(
            digipay_files,
            max_workers=min(2, self.config.max_workers)  # Max 2 for USD and ZWG
        )
        
        self.results["usd"] = digipay_results.get("USD")
        self.results["zwg"] = digipay_results.get("ZWG")
        
        # Log transformation statistics
        total_rows = sum(len(df) for df in [self.results["trustlink"], self.results["usd"], self.results["zwg"]] if df is not None)
        logger.info(f"Total transformed rows: {total_rows:,}")
        
        logger.stage_complete("Dataset Transformation")
    
    def _merge_datasets(self) -> None:
        """Merge all transformed datasets."""
        logger.stage_start("Dataset Merging")
        
        # Collect all non-empty DataFrames
        datasets = []
        for key in ["trustlink", "usd", "zwg"]:
            df = self.results[key]
            if df is not None and len(df) > 0:
                datasets.append(df)
                logger.info(f"Adding {len(df):,} rows from {key}")
        
        if not datasets:
            logger.warning("No datasets to merge")
            self.results["combined"] = pl.DataFrame(schema={
                "BRANCH_CODE": pl.Int64,
                "ACCOUNT_NUMBER": pl.Utf8,
                "ACNTS_PROD_CODE": pl.Int64,
                "ACCOUNT_NAME": pl.Utf8,
                "CURRENCY_CODE": pl.Utf8
            })
            return
        
        # Concatenate all datasets (Polars is optimized for this)
        with tqdm(total=len(datasets), desc="Merging datasets", colour="yellow") as pbar:
            combined_df = pl.concat(datasets, how="vertical")
            pbar.update(len(datasets))
        
        # Ensure correct column order
        required_columns = ["BRANCH_CODE", "ACCOUNT_NUMBER", "ACNTS_PROD_CODE", 
                          "ACCOUNT_NAME", "CURRENCY_CODE"]
        combined_df = combined_df.select(required_columns)
        
        # Final data quality pass (vectorized)
        combined_df = combined_df.with_columns([
            VectorizedSanitizer.sanitize_series(combined_df["ACCOUNT_NUMBER"], "account_number").alias("ACCOUNT_NUMBER"),
            VectorizedSanitizer.sanitize_series(combined_df["ACCOUNT_NAME"], "name").alias("ACCOUNT_NAME")
        ])
        
        # Remove any completely empty rows
        combined_df = combined_df.filter(
            pl.col("ACCOUNT_NUMBER").is_not_null() & 
            pl.col("ACCOUNT_NAME").is_not_null()
        )
        
        self.results["combined"] = combined_df
        
        logger.stage_complete("Dataset Merging")
        logger.info(f"Merged dataset: {len(combined_df):,} rows × {len(combined_df.columns)} columns")
    
    def _validate_final_output(self) -> None:
        """Perform comprehensive validation on the final dataset."""
        logger.stage_start("Final Validation")
        
        combined_df = self.results["combined"]
        
        if len(combined_df) == 0:
            logger.warning("Empty dataset - validation skipped")
            self.results["validation"] = None
            return
        
        # Run comprehensive validation
        validation_result = SchemaValidator.comprehensive_validation(combined_df)
        self.results["validation"] = validation_result
        
        # Log validation results
        if validation_result.is_valid:
            logger.success("✓ Final validation PASSED")
        else:
            logger.error("✗ Final validation FAILED")
        
        # Log errors and warnings
        for error in validation_result.errors[:5]:  # Show first 5 errors
            logger.error(f"  {error}")
        
        for warning in validation_result.warnings[:5]:  # Show first 5 warnings
            logger.warning(f"  {warning}")
        
        # Log statistics
        stats = validation_result.stats
        logger.info(f"Validation statistics: {stats.get('total_rows', 0):,} rows")
        
        if not validation_result.is_valid and len(validation_result.errors) > 0:
            logger.warning(f"Pipeline completed with {len(validation_result.errors)} errors")
        
        logger.stage_complete("Final Validation")
    
    def _save_output(self) -> None:
        """Save the combined dataset with atomic write."""
        logger.stage_start("Output Generation")
        
        combined_df = self.results["combined"]
        
        if len(combined_df) == 0:
            logger.warning("Empty dataset - nothing to save")
            return
        
        # Create temporary file for atomic write
        temp_dir = self.config.output_path.parent / "temp"
        temp_dir.mkdir(exist_ok=True)
        
        with tempfile.NamedTemporaryFile(
            mode='w',
            dir=temp_dir,
            suffix='.csv',
            delete=False,
            encoding='utf-8'
        ) as temp_file:
            temp_path = Path(temp_file.name)
            
            # Write to temporary file
            combined_df.write_csv(
                temp_path,
                include_header=False  # No header as per requirements
            )
            
            # Atomic rename to final location
            final_path = self.config.output_path
            shutil.move(temp_path, final_path)
            
            # Clean up temp directory if empty
            try:
                temp_dir.rmdir()
            except OSError:
                pass  # Directory not empty, leave it
        
        logger.success(f"Output saved: {final_path}")
        logger.info(f"File size: {final_path.stat().st_size:,} bytes")
        
        # Validate the output file
        if not OutputValidator.validate_output_file(final_path):
            logger.warning("Output file validation failed")
        
        logger.stage_complete("Output Generation")
    
    def _generate_reports(self) -> None:
        """Generate data integrity reports."""
        logger.stage_start("Report Generation")
        
        if self.config.dry_run:
            logger.info("Dry run - skipping report generation")
            return
        
        combined_df = self.results["combined"]
        
        if combined_df is not None and len(combined_df) > 0:
            # Generate integrity report
            report_path = OutputValidator.generate_integrity_report(
                combined_df,
                self.config.output_path
            )
            
            logger.info(f"Integrity report: {report_path}")
            
            # Log validation summary
            if self.results["validation"]:
                validation = self.results["validation"]
                summary = [
                    "=" * 60,
                    "VALIDATION SUMMARY",
                    "=" * 60,
                    f"Total rows processed: {validation.stats.get('total_rows', 0):,}",
                    f"Errors: {len(validation.errors)}",
                    f"Warnings: {len(validation.warnings)}",
                    f"Status: {'PASS' if validation.is_valid else 'FAIL'}",
                    "=" * 60
                ]
                
                for line in summary:
                    logger.info(line)
        
        logger.stage_complete("Report Generation")
    
    def get_statistics(self) -> Dict[str, Any]:
        """Get pipeline statistics."""
        stats = {
            "input_files": {
                "trustlink": str(self.config.trustlink_path),
                "usd_digipay": str(self.config.usd_path),
                "zwg_digipay": str(self.config.zwg_path)
            },
            "output_file": str(self.config.output_path),
            "row_counts": {},
            "validation": None
        }
        
        # Add row counts
        for key in ["trustlink", "usd", "zwg", "combined"]:
            df = self.results[key]
            if df is not None:
                stats["row_counts"][key] = len(df)
        
        # Add validation results
        if self.results["validation"]:
            validation = self.results["validation"]
            stats["validation"] = {
                "is_valid": validation.is_valid,
                "error_count": len(validation.errors),
                "warning_count": len(validation.warnings)
            }
        
        return stats