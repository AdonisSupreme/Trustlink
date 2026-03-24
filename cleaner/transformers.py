"""
Data transformation functions for TRUSTLINK and DIGIPAY files.
"""
import polars as pl
from typing import Optional, Dict, Any
from pathlib import Path
from tqdm import tqdm
import concurrent.futures

from config import BRANCH_CODE, PRODUCT_CODE_USD, PRODUCT_CODE_ZWG
from logging import logger
from sanitizers import VectorizedSanitizer

class TrustlinkTransformer:
    """Transforms TRUSTLINK data with vectorized operations."""
    
    @staticmethod
    def transform(file_path: Path, skip_trustlink: bool = False) -> pl.DataFrame:
        """
        Load and transform TRUSTLINK data.
        
        Args:
            file_path: Path to TRUSTLINK Excel file
            skip_trustlink: Whether to skip processing
            
        Returns:
            Transformed DataFrame
        """
        if skip_trustlink or not file_path.exists():
            logger.warning(f"Skipping TRUSTLINK processing: {file_path}")
            # Return empty DataFrame with correct schema
            return pl.DataFrame(schema={
                "BRANCH_CODE": pl.Int64,
                "ACCOUNT_NUMBER": pl.Utf8,
                "ACNTS_PROD_CODE": pl.Int64,
                "ACCOUNT_NAME": pl.Utf8,
                "CURRENCY_CODE": pl.Utf8
            })
        
        logger.stage_start("TRUSTLINK Transformation")
        
        try:
            # Load with PyArrow for performance
            df = pl.read_excel(
                file_path,
                engine='calamine',  # Fast Excel reader
                read_options={"schema_inference_depth": 100}
            )
            
            logger.data_stats(len(df), len(df.columns), "TRUSTLINK")
            
            # Map columns to target schema
            # Assuming TRUSTLINK has same structure as target
            column_mapping = {}
            for col in df.columns:
                col_lower = col.lower()
                if "branch" in col_lower or "code" in col_lower:
                    column_mapping[col] = "BRANCH_CODE"
                elif "account" in col_lower and ("num" in col_lower or "no" in col_lower):
                    column_mapping[col] = "ACCOUNT_NUMBER"
                elif "prod" in col_lower:
                    column_mapping[col] = "ACNTS_PROD_CODE"
                elif "name" in col_lower:
                    column_mapping[col] = "ACCOUNT_NAME"
                elif "currency" in col_lower:
                    column_mapping[col] = "CURRENCY_CODE"
            
            # Rename columns to standard names
            rename_dict = {}
            for src_col, field_type in column_mapping.items():
                rename_dict[src_col] = field_type
            
            df = df.rename(rename_dict)
            
            # Ensure all required columns exist
            required_columns = ["BRANCH_CODE", "ACCOUNT_NUMBER", "ACNTS_PROD_CODE", 
                              "ACCOUNT_NAME", "CURRENCY_CODE"]
            
            for col in required_columns:
                if col not in df.columns:
                    df = df.with_columns(pl.lit(None).alias(col))
            
            # Select and order columns
            df = df.select(required_columns)
            
            # Sanitize all columns
            df = VectorizedSanitizer.sanitize_dataframe(df)
            
            logger.stage_complete("TRUSTLINK Transformation")
            logger.data_stats(len(df), len(df.columns), "TRUSTLINK (transformed)")
            
            return df
            
        except Exception as e:
            logger.error(f"TRUSTLINK transformation failed: {str(e)}")
            raise

class DigipayTransformer:
    """Transforms DIGIPAY (USD and ZWG) data with vectorized operations."""
    
    @staticmethod
    def transform_usd(file_path: Path) -> pl.DataFrame:
        """Transform USD_DIGIPAY data."""
        return DigipayTransformer._transform_digipay(file_path, "USD", PRODUCT_CODE_USD)
    
    @staticmethod
    def transform_zwg(file_path: Path) -> pl.DataFrame:
        """Transform ZWG_DIGIPAY data."""
        return DigipayTransformer._transform_digipay(file_path, "ZWG", PRODUCT_CODE_ZWG)
    
    @staticmethod
    def _transform_digipay(file_path: Path, currency: str, product_code: int) -> pl.DataFrame:
        """
        Transform DIGIPAY data with vectorized operations.
        
        Args:
            file_path: Path to DIGIPAY Excel file
            currency: Currency code ("USD" or "ZWG")
            product_code: Product code (150 for USD, 151 for ZWG)
            
        Returns:
            Transformed DataFrame
        """
        logger.stage_start(f"{currency}_DIGIPAY Transformation")
        
        try:
            # Load with PyArrow for performance
            df = pl.read_excel(
                file_path,
                engine='calamine',
                read_options={"schema_inference_depth": 100}
            )
            
            logger.data_stats(len(df), len(df.columns), f"{currency}_DIGIPAY")
            
            # Find source columns (case-insensitive)
            account_col = None
            name_col = None
            
            for col in df.columns:
                col_lower = col.lower()
                if "account" in col_lower and ("no" in col_lower or "num" in col_lower):
                    account_col = col
                elif "customer" in col_lower and "name" in col_lower:
                    name_col = col
                elif "name" in col_lower and account_col is None:  # Fallback
                    name_col = col
            
            if not account_col:
                raise ValueError(f"No account number column found in {currency}_DIGIPAY")
            if not name_col:
                raise ValueError(f"No customer name column found in {currency}_DIGIPAY")
            
            # Create target DataFrame with vectorized operations
            target_df = pl.DataFrame({
                "BRANCH_CODE": pl.repeat(BRANCH_CODE, len(df), eager=True).cast(pl.Int64),
                "ACCOUNT_NUMBER": df[account_col].cast(pl.Utf8),
                "ACNTS_PROD_CODE": pl.repeat(product_code, len(df), eager=True).cast(pl.Int64),
                "ACCOUNT_NAME": df[name_col].cast(pl.Utf8),
                "CURRENCY_CODE": pl.repeat(currency, len(df), eager=True).cast(pl.Utf8)
            })
            
            # Sanitize account numbers and names
            target_df = target_df.with_columns([
                VectorizedSanitizer.sanitize_series(target_df["ACCOUNT_NUMBER"], "account_number").alias("ACCOUNT_NUMBER"),
                VectorizedSanitizer.sanitize_series(target_df["ACCOUNT_NAME"], "name").alias("ACCOUNT_NAME")
            ])
            
            logger.stage_complete(f"{currency}_DIGIPAY Transformation")
            logger.data_stats(len(target_df), len(target_df.columns), f"{currency}_DIGIPAY (transformed)")
            
            return target_df
            
        except Exception as e:
            logger.error(f"{currency}_DIGIPAY transformation failed: {str(e)}")
            raise
    
    @staticmethod
    def transform_batch(file_paths: Dict[str, Path], max_workers: int = 4) -> Dict[str, pl.DataFrame]:
        """
        Transform multiple DIGIPAY files in parallel.
        
        Args:
            file_paths: Dictionary mapping currency to file path
            max_workers: Maximum number of parallel workers
            
        Returns:
            Dictionary mapping currency to transformed DataFrame
        """
        results = {}
        
        with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as executor:
            # Submit transformation tasks
            future_to_currency = {}
            
            for currency, file_path in file_paths.items():
                if currency == "USD":
                    future = executor.submit(DigipayTransformer.transform_usd, file_path)
                elif currency == "ZWG":
                    future = executor.submit(DigipayTransformer.transform_zwg, file_path)
                else:
                    continue
                
                future_to_currency[future] = currency
            
            # Collect results with progress bar
            with tqdm(total=len(future_to_currency), 
                     desc="Transforming DIGIPAY files", 
                     colour="magenta") as pbar:
                
                for future in concurrent.futures.as_completed(future_to_currency):
                    currency = future_to_currency[future]
                    try:
                        results[currency] = future.result()
                        pbar.update(1)
                        pbar.set_postfix_str(f"{currency} completed")
                    except Exception as e:
                        logger.error(f"Failed to transform {currency}: {str(e)}")
                        raise
        
        return results