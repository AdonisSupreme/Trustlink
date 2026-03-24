"""
Vectorized text cleaning and string normalization functions.
"""
import re
import polars as pl
from typing import Optional, Tuple
import unicodedata

class VectorizedSanitizer:
    """
    High-performance, vectorized string sanitization using Polars.
    Avoids Python loops and .apply() operations.
    """
    
    # Compiled regex patterns for performance
    CONTROL_CHARS = re.compile(r'[\x00-\x1F\x7F-\x9F]')
    MULTIPLE_SPACES = re.compile(r'\s+')
    
    # Field-specific patterns
    ACCOUNT_NUMBER_PATTERN = re.compile(r'[^\w\-\.]')  # Allow alnum, hyphen, dot
    NAME_PATTERN = re.compile(r'[^\w\s\-\'\.\,\(\)]', re.UNICODE)  # Allow reasonable punctuation
    
    @staticmethod
    def sanitize_series(series: pl.Series, field_type: str = "generic") -> pl.Series:
        """
        Vectorized sanitization of a Polars Series.
        
        Args:
            series: Polars Series to sanitize
            field_type: Type of field ("account_number", "name", or "generic")
            
        Returns:
            Sanitized Polars Series
        """
        # Convert to string type if needed
        if series.dtype != pl.Utf8:
            series = series.cast(pl.Utf8)
        
        # Step 1: Remove control characters (vectorized)
        series = series.str.replace_all(VectorizedSanitizer.CONTROL_CHARS.pattern, '')
        
        # Step 2: Normalize whitespace (vectorized)
        series = series.str.replace_all(VectorizedSanitizer.MULTIPLE_SPACES.pattern, ' ')
        series = series.str.strip_chars()
        
        # Step 3: Field-specific cleaning
        if field_type == "account_number":
            series = series.str.replace_all(VectorizedSanitizer.ACCOUNT_NUMBER_PATTERN.pattern, '')
        elif field_type == "name":
            # Remove characters not in allowed set (Unicode-aware)
            series = series.str.replace_all(VectorizedSanitizer.NAME_PATTERN.pattern, '')
            # Additional normalization for names
            series = series.str.to_titlecase()  # Title case for consistency
        
        return series
    
    @staticmethod
    def sanitize_dataframe(df: pl.DataFrame, column_mapping: dict = None) -> pl.DataFrame:
        """
        Sanitize an entire DataFrame using vectorized operations.
        
        Args:
            df: Polars DataFrame to sanitize
            column_mapping: Dictionary mapping column names to field types
            
        Returns:
            Sanitized Polars DataFrame
        """
        if column_mapping is None:
            # Default mapping based on column names
            column_mapping = {}
            for col in df.columns:
                col_lower = col.lower()
                if "account" in col_lower and ("num" in col_lower or "no" in col_lower):
                    column_mapping[col] = "account_number"
                elif "name" in col_lower:
                    column_mapping[col] = "name"
                else:
                    column_mapping[col] = "generic"
        
        # Apply sanitization to each column using vectorized operations
        for col, field_type in column_mapping.items():
            if col in df.columns:
                df = df.with_columns(
                    VectorizedSanitizer.sanitize_series(df[col], field_type).alias(col)
                )
        
        return df
    
    @staticmethod
    def normalize_account_number(account_series: pl.Series) -> pl.Series:
        """
        Specialized normalization for account numbers.
        
        Args:
            account_series: Series of account numbers
            
        Returns:
            Normalized account numbers
        """
        # Remove all non-alphanumeric characters except hyphen and dot
        normalized = account_series.str.replace_all(r'[^\w\-\.]', '')
        
        # Ensure consistent formatting
        normalized = normalized.str.to_uppercase()
        
        return normalized
    
    @staticmethod
    def normalize_name(name_series: pl.Series) -> pl.Series:
        """
        Specialized normalization for names.
        
        Args:
            name_series: Series of names
            
        Returns:
            Normalized names
        """
        # Remove excess whitespace and normalize Unicode
        normalized = name_series.str.replace_all(r'\s+', ' ')
        normalized = normalized.str.strip_chars()
        
        # Title case for consistency
        normalized = normalized.str.to_titlecase()
        
        return normalized
    
    @staticmethod
    def validate_and_sanitize_account_numbers(account_series: pl.Series) -> Tuple[pl.Series, pl.Series]:
        """
        Validate account numbers and return sanitized version with validation mask.
        
        Args:
            account_series: Series of account numbers
            
        Returns:
            Tuple of (sanitized_series, valid_mask)
        """
        # Sanitize first
        sanitized = VectorizedSanitizer.normalize_account_number(account_series)
        
        # Create validation mask (vectorized)
        # Check length between 4 and 32
        length_ok = sanitized.str.len_chars().is_between(4, 32)
        
        # Check pattern (alnum, hyphen, dot only)
        pattern_ok = sanitized.str.contains(r'^[\w\-\.]+$')
        
        # Combined validation
        valid_mask = length_ok & pattern_ok
        
        return sanitized, valid_mask
    
    @staticmethod
    def validate_and_sanitize_names(name_series: pl.Series) -> Tuple[pl.Series, pl.Series]:
        """
        Validate names and return sanitized version with validation mask.
        
        Args:
            name_series: Series of names
            
        Returns:
            Tuple of (sanitized_series, valid_mask)
        """
        # Sanitize first
        sanitized = VectorizedSanitizer.normalize_name(name_series)
        
        # Create validation mask (vectorized)
        # Check length between 2 and 100
        length_ok = sanitized.str.len_chars().is_between(2, 100)
        
        # Check for suspicious patterns (like phone numbers)
        has_phone = sanitized.str.contains(r'\d{10,}')
        
        # Combined validation
        valid_mask = length_ok & ~has_phone
        
        return sanitized, valid_mask