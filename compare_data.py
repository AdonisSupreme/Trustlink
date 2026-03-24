import os
import re
import argparse
import pandas as pd
import numpy as np
from datetime import datetime
from tqdm import tqdm
from colorama import Fore, Style, init
import warnings
import hashlib
import difflib
from collections import Counter
import json
import sys
import chardet
import io

warnings.filterwarnings('ignore')
init(autoreset=True)

# ============================================================
# CONFIG
# ============================================================
COMPARE_DIR = "./compare"
REPORT_DIR = "./reports"
LOG_DIR = "./logs/comparison"

os.makedirs(COMPARE_DIR, exist_ok=True)
os.makedirs(REPORT_DIR, exist_ok=True)
os.makedirs(LOG_DIR, exist_ok=True)

DEFAULT_REPORT_NAME = f"DATA_COMPARISON_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
LOG_FILE = os.path.join(LOG_DIR, f"comparison_{datetime.now().strftime('%Y%m%d_%H%M%S')}.log")

# Expected columns from the original pipeline
EXPECTED_COLUMNS = ["BRANCH_CODE", "ACCOUNT_NUMBER", "ACNTS_PROD_CODE", "ACCOUNT_NAME", "CURRENCY_CODE"]

# ============================================================
# LOGGING SYSTEM (Enhanced with comparison-specific levels)
# ============================================================
def log_to_file(message):
    with open(LOG_FILE, "a", encoding="utf-8") as f:
        f.write(f"{datetime.now()} - {message}\n")

def log(message, color=Fore.WHITE, level="INFO", verbose=False, args=None):
    formatted = f"[{level}] {message}"
    
    # Always print if no args or verbose flag
    if args is None or (args.verbose if hasattr(args, 'verbose') else False) or level in ["ERROR", "WARNING", "DIFF", "STATS", "SUCCESS"]:
        print(color + formatted + Style.RESET_ALL)
    
    log_to_file(formatted)

def log_info(msg, **k):    log(msg, Fore.CYAN, "INFO", **k)
def log_success(msg, **k): log(msg, Fore.GREEN, "SUCCESS", **k)
def log_warning(msg, **k): log(msg, Fore.YELLOW, "WARNING", **k)
def log_error(msg, **k):   log(msg, Fore.RED, "ERROR", **k)
def log_diff(msg, **k):    log(msg, Fore.MAGENTA, "DIFF", **k)
def log_stats(msg, **k):   log(msg, Fore.BLUE, "STATS", **k)


def normalize_name_for_compare(val):
    """Normalize account name to match cleaning in cleaner.py
    Removes any non-ASCII letter/digit/space characters and trims edges.
    Preserves internal spacing (including double spaces) to match manual pipeline.
    """
    if not isinstance(val, str):
        return val
    v = val.strip()
    v = re.sub(r'[^A-Za-z0-9 ]+', '', v)
    return v

# ============================================================
# ENHANCED DATA LOADING FOR TRUSTLINK/DIGIPAY OUTPUT FILES
# ============================================================
def detect_file_encoding(filepath):
    """
    Detect file encoding using chardet
    """
    try:
        with open(filepath, 'rb') as f:
            raw_data = f.read(100000)  # Read first 100KB for detection
            result = chardet.detect(raw_data)
            return result['encoding'], result['confidence']
    except Exception:
        return 'utf-8', 0.0

def load_trustlink_format_file(filepath, args, label="Dataset"):
    """
    Load Trustlink/Digipay format files (no extension, CSV format without headers)
    """
    log_info(f"Loading {label} from: {filepath}", args=args)
    
    if not os.path.exists(filepath):
        log_error(f"File not found: {filepath}", args=args)
        raise FileNotFoundError(f"File not found: {filepath}")
    
    try:
        # Get file size for logging
        file_size = os.path.getsize(filepath)
        log_info(f"File size: {file_size:,} bytes", args=args)
        
        # Detect encoding
        encoding, confidence = detect_file_encoding(filepath)
        log_info(f"Detected encoding: {encoding} (confidence: {confidence:.2%})", args=args)
        
        # Read first few lines to understand structure
        with open(filepath, 'r', encoding=encoding, errors='replace') as f:
            sample_lines = [next(f) for _ in range(5)]
        
        # Analyze structure
        delimiter = ','
        line_counts = [len(line.strip().split(',')) for line in sample_lines if line.strip()]
        
        if not line_counts:
            log_error("File appears to be empty", args=args)
            raise ValueError("Empty file")
        
        expected_columns = len(EXPECTED_COLUMNS)
        actual_columns = Counter(line_counts).most_common(1)[0][0]
        
        log_info(f"Expected columns: {expected_columns}, Most common actual: {actual_columns}", args=args)
        
        # Load the file based on detected structure with robust encoding fallbacks
        def try_read(encodings, use_chunks=False):
            last_exc = None
            for enc in encodings:
                try:
                    if use_chunks:
                        chunks = []
                        for chunk in pd.read_csv(filepath, header=None, encoding=enc,
                                                 delimiter=delimiter, chunksize=100000,
                                                 dtype=str, on_bad_lines='skip'):
                            chunks.append(chunk)
                        return pd.concat(chunks, ignore_index=True)
                    else:
                        return pd.read_csv(filepath, header=None, encoding=enc,
                                           delimiter=delimiter, dtype=str, on_bad_lines='skip')
                except UnicodeDecodeError as ude:
                    last_exc = ude
                    continue
                except Exception as e:
                    # Try python engine as a fallback for parsing quirks
                    try:
                        if use_chunks:
                            chunks = []
                            for chunk in pd.read_csv(filepath, header=None, encoding=enc,
                                                     delimiter=delimiter, engine='python', chunksize=100000,
                                                     dtype=str, on_bad_lines='skip'):
                                chunks.append(chunk)
                            return pd.concat(chunks, ignore_index=True)
                        else:
                            return pd.read_csv(filepath, header=None, encoding=enc,
                                               delimiter=delimiter, engine='python', dtype=str,
                                               on_bad_lines='skip')
                    except Exception as e2:
                        last_exc = e2
                        continue
            # If all encodings failed, return the last exception
            if last_exc:
                raise last_exc

        encodings_to_try = []
        if encoding:
            encodings_to_try.append(encoding)
        encodings_to_try.extend(['utf-8', 'utf-8-sig', 'latin-1', 'cp1252', 'iso-8859-1'])

        try:
            if file_size > 100 * 1024 * 1024:  # > 100MB
                log_info("Large file detected, using chunked reading...", args=args)
                df = try_read(encodings_to_try, use_chunks=True)
            else:
                df = try_read(encodings_to_try, use_chunks=False)
        except Exception as e:
            log_warning(f"Standard CSV load failed with tried encodings {encodings_to_try}: {e}, attempting decoded fallback", args=args)
            # Last resort: read as binary, decode replacing errors, then parse from StringIO
            with open(filepath, 'rb') as fb:
                raw = fb.read()
            text = None
            for enc in encodings_to_try:
                try:
                    text = raw.decode(enc)
                    break
                except Exception:
                    continue
            if text is None:
                text = raw.decode('utf-8', errors='replace')

            df = pd.read_csv(io.StringIO(text), header=None, delimiter=delimiter, dtype=str, on_bad_lines='skip')
        
        # Clean column names and assign expected names
        if len(df.columns) == len(EXPECTED_COLUMNS):
            df.columns = EXPECTED_COLUMNS
            log_success(f"Assigned expected column names: {', '.join(EXPECTED_COLUMNS)}", args=args)
        else:
            log_warning(f"Column count mismatch: expected {len(EXPECTED_COLUMNS)}, got {len(df.columns)}", args=args)
            # Try to match as many columns as possible
            if len(df.columns) > len(EXPECTED_COLUMNS):
                df = df.iloc[:, :len(EXPECTED_COLUMNS)]
                df.columns = EXPECTED_COLUMNS
                log_warning(f"Truncated to first {len(EXPECTED_COLUMNS)} columns", args=args)
            elif len(df.columns) < len(EXPECTED_COLUMNS):
                # Fill missing columns with NaN
                for i in range(len(df.columns), len(EXPECTED_COLUMNS)):
                    df[EXPECTED_COLUMNS[i]] = np.nan
                log_warning(f"Added missing columns with NaN values", args=args)
        
        # Data type conversion for specific columns
        type_conversions = {
            'BRANCH_CODE': 'int',
            'ACNTS_PROD_CODE': 'int',
        }
        
        for col, dtype in type_conversions.items():
            if col in df.columns:
                try:
                    if dtype == 'int':
                        df[col] = pd.to_numeric(df[col], errors='coerce')
                    log_info(f"Converted {col} to {dtype}", args=args)
                except Exception as e:
                    log_warning(f"Failed to convert {col} to {dtype}: {e}", args=args)
        
        # Clean whitespace from string columns
        string_cols = ['ACCOUNT_NUMBER', 'ACCOUNT_NAME', 'CURRENCY_CODE']
        for col in string_cols:
            if col in df.columns:
                df[col] = df[col].astype(str).str.strip()
                log_info(f"Cleaned whitespace from {col}", args=args)
        
        # Extract metadata
        metadata = {
            'file_path': filepath,
            'file_size': file_size,
            'file_mtime': datetime.fromtimestamp(os.path.getmtime(filepath)).strftime('%Y-%m-%d %H:%M:%S'),
            'file_ctime': datetime.fromtimestamp(os.path.getctime(filepath)).strftime('%Y-%m-%d %H:%M:%S'),
            'rows': len(df),
            'columns': len(df.columns),
            'total_cells': len(df) * len(df.columns),
            'null_count': df.isnull().sum().sum(),
            'duplicate_rows': df.duplicated().sum(),
            'data_hash': hashlib.md5(pd.util.hash_pandas_object(df, index=False).values).hexdigest()[:16],
            'column_names': list(df.columns),
            'dtypes': {col: str(df[col].dtype) for col in df.columns},
            'encoding': encoding,
            'encoding_confidence': confidence
        }
        
        log_success(f"{label} loaded successfully: {metadata['rows']:,} rows, {metadata['columns']} columns", args=args)
        log_stats(f"{label} quality - Null cells: {metadata['null_count']:,} ({metadata['null_count']/metadata['total_cells']*100:.1f}%), "
                 f"Duplicates: {metadata['duplicate_rows']:,}", args=args)
        
        # Display sample data
        if args.verbose and len(df) > 0:
            log_info(f"Sample data (first 3 rows):", args=args)
            for i in range(min(3, len(df))):
                log_info(f"  Row {i}: {', '.join([str(df.iloc[i][col])[:50] for col in EXPECTED_COLUMNS])}", args=args)
        
        return df, metadata
        
    except Exception as e:
        log_error(f"Failed to load {label}: {str(e)}", args=args)
        import traceback
        log_error(traceback.format_exc(), args=args)
        raise

# ============================================================
# SCHEMA COMPARISON FUNCTIONS (Enhanced for Trustlink format)
# ============================================================
def compare_schemas(df1_meta, df2_meta, args):
    """
    Compare schema/structure between two Trustlink datasets
    """
    log_info("Comparing dataset schemas...", args=args)
    
    differences = {
        'column_count_match': df1_meta['columns'] == df2_meta['columns'],
        'row_count_match': df1_meta['rows'] == df2_meta['rows'],
        'column_names_match': set(df1_meta['column_names']) == set(df2_meta['column_names']),
        'column_order_match': df1_meta['column_names'] == df2_meta['column_names'],
        'dtype_differences': {},
        'missing_columns': {},
        'extra_columns': {},
        'encoding_match': df1_meta.get('encoding') == df2_meta.get('encoding')
    }
    
    # Column presence comparison
    cols1 = set(df1_meta['column_names'])
    cols2 = set(df2_meta['column_names'])
    
    differences['missing_in_second'] = list(cols1 - cols2)
    differences['missing_in_first'] = list(cols2 - cols1)
    
    # Data type comparison for common columns
    common_cols = cols1.intersection(cols2)
    for col in common_cols:
        dtype1 = df1_meta['dtypes'][col]
        dtype2 = df2_meta['dtypes'][col]
        if dtype1 != dtype2:
            differences['dtype_differences'][col] = {
                'first': dtype1,
                'second': dtype2,
                'compatible': check_dtype_compatibility(dtype1, dtype2)
            }
    
    # Log results with Trustlink-specific checks
    log_info("=" * 60, args=args)
    log_info("SCHEMA COMPARISON RESULTS", args=args)
    log_info("=" * 60, args=args)
    
    if differences['column_count_match']:
        log_success(f"✓ Column counts match: {df1_meta['columns']} columns", args=args)
    else:
        log_diff(f"✗ Column count mismatch: {df1_meta['columns']} vs {df2_meta['columns']}", args=args)
    
    if differences['row_count_match']:
        log_success(f"✓ Row counts match: {df1_meta['rows']:,} rows", args=args)
    else:
        diff = abs(df1_meta['rows'] - df2_meta['rows'])
        log_diff(f"✗ Row count mismatch: {df1_meta['rows']:,} vs {df2_meta['rows']:,} (difference: {diff:,})", args=args)
    
    if differences['column_names_match']:
        log_success(f"✓ Column names match", args=args)
    else:
        log_warning("⚠ Column names don't match exactly", args=args)
        if differences['missing_in_second']:
            log_error(f"  Columns missing in second dataset: {', '.join(differences['missing_in_second'])}", args=args)
        if differences['missing_in_first']:
            log_error(f"  Columns missing in first dataset: {', '.join(differences['missing_in_first'])}", args=args)
    
    if differences['column_order_match']:
        log_success(f"✓ Column order matches", args=args)
    else:
        log_warning("⚠ Column order differs", args=args)
        if args.verbose:
            log_info(f"  First dataset order: {', '.join(df1_meta['column_names'])}", args=args)
            log_info(f"  Second dataset order: {', '.join(df2_meta['column_names'])}", args=args)
    
    if differences['encoding_match']:
        encoding = df1_meta.get('encoding', 'unknown')
        log_success(f"✓ File encodings match: {encoding}", args=args)
    else:
        log_warning(f"⚠ File encodings differ: {df1_meta.get('encoding', 'unknown')} vs {df2_meta.get('encoding', 'unknown')}", args=args)
    
    if differences['dtype_differences']:
        log_warning(f"⚠ Data type differences found: {len(differences['dtype_differences'])}", args=args)
        for col, diff in differences['dtype_differences'].items():
            compat = "✓ Compatible" if diff['compatible'] else "✗ Incompatible"
            log_warning(f"  {col}: {diff['first']} vs {diff['second']} ({compat})", args=args)
    
    log_info("=" * 60, args=args)
    
    return differences

def check_dtype_compatibility(dtype1, dtype2):
    """
    Check if two pandas dtypes are compatible for Trustlink data
    """
    # For Trustlink format, we're more flexible
    if dtype1 == dtype2:
        return True
    
    numeric_types = ['int64', 'int32', 'float64', 'float32', 'int', 'float']
    string_types = ['object', 'string', 'str']
    
    # Both numeric
    if any(numeric in dtype1 for numeric in numeric_types) and any(numeric in dtype2 for numeric in numeric_types):
        return True
    
    # Both string-like
    if any(string in dtype1 for string in string_types) and any(string in dtype2 for string in string_types):
        return True
    
    # Object can be anything
    if 'object' in dtype1 or 'object' in dtype2:
        return True
    
    return False

# ============================================================
# DATA COMPARISON FUNCTIONS (Enhanced for Trustlink format)
# ============================================================
def compare_data_values(df1, df2, schema_diff, args):
    """
    Compare actual data values between two Trustlink datasets
    """
    log_info("Comparing data values...", args=args)
    
    comparison_results = {
        'identical': False,
        'matching_rows': 0,
        'different_rows': 0,
        'unique_to_first': 0,
        'unique_to_second': 0,
        'cell_by_cell_diff': {
            'total_cells': 0,
            'matching_cells': 0,
            'different_cells': 0,
            'null_differences': 0
        },
        'column_specific_diffs': {},
        'sample_differences': [],
        'currency_distribution': {},
        'product_code_distribution': {}
    }
    
    # Quick check for byte-for-byte equality
    try:
        if df1.equals(df2):
            comparison_results['identical'] = True
            comparison_results['matching_rows'] = len(df1)
            log_success("Datasets are IDENTICAL (exact match)", args=args)
            return comparison_results
    except Exception:
        pass  # Continue with detailed comparison
    
    # Prepare dataframes for comparison
    df1_prep = df1.copy()
    df2_prep = df2.copy()
    
    # Ensure consistent column order
    common_cols = sorted(list(set(df1_prep.columns).intersection(set(df2_prep.columns))))
    df1_prep = df1_prep[common_cols]
    df2_prep = df2_prep[common_cols]
    
    # Convert to string for comparison (handles numeric vs string differences)
    df1_str = df1_prep.astype(str)
    df2_str = df2_prep.astype(str)
    
    # Sort by key columns if available
    sort_cols = []
    if 'ACCOUNT_NUMBER' in common_cols:
        sort_cols.append('ACCOUNT_NUMBER')
    if 'BRANCH_CODE' in common_cols and sort_cols:
        sort_cols.append('BRANCH_CODE')
    
    if sort_cols:
        try:
            df1_sorted = df1_str.sort_values(by=sort_cols).reset_index(drop=True)
            df2_sorted = df2_str.sort_values(by=sort_cols).reset_index(drop=True)
            log_info(f"Sorted datasets by: {sort_cols}", args=args)
        except Exception as e:
            log_warning(f"Could not sort by {sort_cols}: {e}", args=args)
            df1_sorted = df1_str.copy()
            df2_sorted = df2_str.copy()
    else:
        df1_sorted = df1_str.copy()
        df2_sorted = df2_str.copy()
        log_warning("No suitable key columns found for sorting", args=args)
    
    # Row-by-row comparison with progress bar
    total_rows = min(len(df1_sorted), len(df2_sorted))
    max_rows = max(len(df1_sorted), len(df2_sorted))
    
    log_info(f"Comparing {total_rows:,} rows (min) out of {len(df1):,} and {len(df2):,} rows", args=args)
    
    if total_rows == 0:
        log_error("No rows to compare", args=args)
        return comparison_results
    
    differences_found = []
    mismatch_details = []
    
    with tqdm(total=total_rows, desc="Comparing rows", colour="yellow", bar_format="{l_bar}{bar}| {n_fmt}/{total_fmt} [{elapsed}<{remaining}]") as pbar:
        for idx in range(total_rows):
            row1 = df1_sorted.iloc[idx]
            row2 = df2_sorted.iloc[idx]
            
            row_equal = True
            row_diffs = {}
            
            for col in common_cols:
                val1 = row1[col]
                val2 = row2[col]
                
                # Handle special cases for Trustlink data
                if col == 'ACCOUNT_NAME':
                    # Account names might have minor differences in spacing/punctuation
                    val1_clean = str(val1).strip().lower()
                    val2_clean = str(val2).strip().lower()
                    if val1_clean != val2_clean:
                        row_equal = False
                        row_diffs[col] = {
                            'first': val1,
                            'second': val2,
                            'type': 'value_mismatch',
                            'note': 'Account name differs'
                        }
                elif col == 'ACCOUNT_NUMBER':
                    # Account numbers should match exactly
                    if str(val1).strip() != str(val2).strip():
                        row_equal = False
                        row_diffs[col] = {
                            'first': val1,
                            'second': val2,
                            'type': 'value_mismatch',
                            'note': 'Account number mismatch'
                        }
                else:
                    # Other columns
                    if str(val1).strip() != str(val2).strip():
                        row_equal = False
                        row_diffs[col] = {
                            'first': val1,
                            'second': val2,
                            'type': 'value_mismatch'
                        }
            
            if row_equal:
                comparison_results['matching_rows'] += 1
            else:
                comparison_results['different_rows'] += 1
                
                if row_diffs and len(differences_found) < 20:  # Store more samples
                    differences_found.append({
                        'row_index': idx,
                        'differences': row_diffs,
                        'first_sample': {col: df1_prep.iloc[idx][col] for col in common_cols},
                        'second_sample': {col: df2_prep.iloc[idx][col] for col in common_cols}
                    })
                
                # Count cell differences
                comparison_results['cell_by_cell_diff']['different_cells'] += len(row_diffs)
                comparison_results['cell_by_cell_diff']['matching_cells'] += (len(common_cols) - len(row_diffs))
            
            pbar.update(1)
    
    # Handle rows beyond the minimum
    if len(df1_sorted) > len(df2_sorted):
        extra_rows = len(df1_sorted) - len(df2_sorted)
        comparison_results['unique_to_first'] = extra_rows
        log_warning(f"First dataset has {extra_rows:,} extra rows", args=args)
    elif len(df2_sorted) > len(df1_sorted):
        extra_rows = len(df2_sorted) - len(df1_sorted)
        comparison_results['unique_to_second'] = extra_rows
        log_warning(f"Second dataset has {extra_rows:,} extra rows", args=args)
    
    # Calculate statistics
    total_cells_compared = total_rows * len(common_cols)
    comparison_results['cell_by_cell_diff']['total_cells'] = total_cells_compared
    
    # Analyze distributions
    if 'CURRENCY_CODE' in common_cols:
        currency1 = df1['CURRENCY_CODE'].value_counts().to_dict()
        currency2 = df2['CURRENCY_CODE'].value_counts().to_dict()
        comparison_results['currency_distribution'] = {
            'first': currency1,
            'second': currency2
        }
    
    if 'ACNTS_PROD_CODE' in common_cols:
        prod1 = df1['ACNTS_PROD_CODE'].value_counts().to_dict()
        prod2 = df2['ACNTS_PROD_CODE'].value_counts().to_dict()
        comparison_results['product_code_distribution'] = {
            'first': prod1,
            'second': prod2
        }
    
    # Store sample differences
    comparison_results['sample_differences'] = differences_found
    
    # Log results
    log_info("=" * 60, args=args)
    log_info("DATA VALUE COMPARISON RESULTS", args=args)
    log_info("=" * 60, args=args)
    
    match_percent = (comparison_results['matching_rows'] / total_rows) * 100 if total_rows > 0 else 0
    match_color = Fore.GREEN if match_percent > 95 else Fore.YELLOW if match_percent > 80 else Fore.RED
    
    log_info(f"Rows compared: {total_rows:,}", args=args)
    log(f"Matching rows: {comparison_results['matching_rows']:,} ({match_percent:.1f}%)", 
        match_color, "STATS", args=args)
    log(f"Different rows: {comparison_results['different_rows']:,} ({100-match_percent:.1f}%)", 
        Fore.YELLOW if comparison_results['different_rows'] > 0 else Fore.GREEN, "STATS", args=args)
    
    if comparison_results['unique_to_first'] > 0:
        log_warning(f"Rows unique to first dataset: {comparison_results['unique_to_first']:,}", args=args)
    
    if comparison_results['unique_to_second'] > 0:
        log_warning(f"Rows unique to second dataset: {comparison_results['unique_to_second']:,}", args=args)
    
    # Show distribution differences
    if 'CURRENCY_CODE' in common_cols:
        log_info("Currency Distribution:", args=args)
        for currency in set(list(currency1.keys()) + list(currency2.keys())):
            count1 = currency1.get(currency, 0)
            count2 = currency2.get(currency, 0)
            if count1 != count2:
                log_diff(f"  {currency}: {count1:,} vs {count2:,} (diff: {count1-count2:,})", args=args)
            else:
                log_info(f"  {currency}: {count1:,} (matches)", args=args)
    
    # Show sample differences
    if differences_found and args.verbose:
        log_info("Sample differences found:", args=args)
        for i, diff in enumerate(differences_found[:5]):
            log_info(f"  Row {diff['row_index']}:", args=args)
            for col, details in diff['differences'].items():
                log_warning(f"    {col}: '{details['first'][:50]}' vs '{details['second'][:50]}'", args=args)
    
    log_info("=" * 60, args=args)
    
    return comparison_results

# ============================================================
# ENHANCED DATA QUALITY COMPARISON
# ============================================================
def compare_data_quality(df1, df2, args):
    """
    Compare data quality metrics between datasets
    """
    log_info("Comparing data quality metrics...", args=args)
    
    quality_metrics = {
        'completeness': {},
        'uniqueness': {},
        'validity': {},
        'consistency': {}
    }
    
    common_cols = set(df1.columns).intersection(set(df2.columns))
    
    for col in common_cols:
        # Completeness (non-null ratio)
        null_count1 = df1[col].isnull().sum() if col in df1.columns else len(df1)
        null_count2 = df2[col].isnull().sum() if col in df2.columns else len(df2)
        
        quality_metrics['completeness'][col] = {
            'first': 1 - (null_count1 / len(df1)) if len(df1) > 0 else 0,
            'second': 1 - (null_count2 / len(df2)) if len(df2) > 0 else 0,
            'null_count_first': int(null_count1),
            'null_count_second': int(null_count2)
        }
        
        # Uniqueness
        unique_count1 = df1[col].nunique() if col in df1.columns else 0
        unique_count2 = df2[col].nunique() if col in df2.columns else 0
        
        quality_metrics['uniqueness'][col] = {
            'first': unique_count1 / len(df1) if len(df1) > 0 else 0,
            'second': unique_count2 / len(df2) if len(df2) > 0 else 0,
            'unique_count_first': int(unique_count1),
            'unique_count_second': int(unique_count2)
        }
    
    # Overall data quality scores
    overall_quality = {
        'first': {
            'completeness': np.mean([m['first'] for m in quality_metrics['completeness'].values()]) if quality_metrics['completeness'] else 0,
            'uniqueness': np.mean([m['first'] for m in quality_metrics['uniqueness'].values()]) if quality_metrics['uniqueness'] else 0
        },
        'second': {
            'completeness': np.mean([m['second'] for m in quality_metrics['completeness'].values()]) if quality_metrics['completeness'] else 0,
            'uniqueness': np.mean([m['second'] for m in quality_metrics['uniqueness'].values()]) if quality_metrics['uniqueness'] else 0
        }
    }
    
    quality_metrics['overall'] = overall_quality
    
    # Trustlink-specific validation
    quality_metrics['trustlink_specific'] = {
        'account_number_format': {
            'first_valid': validate_account_numbers(df1['ACCOUNT_NUMBER'] if 'ACCOUNT_NUMBER' in df1.columns else pd.Series()),
            'second_valid': validate_account_numbers(df2['ACCOUNT_NUMBER'] if 'ACCOUNT_NUMBER' in df2.columns else pd.Series())
        }
    }
    
    return quality_metrics

def validate_account_numbers(series):
    """Validate Trustlink account number format"""
    if len(series) == 0:
        return {'valid': 0, 'invalid': 0, 'percent_valid': 0}
    
    # Account numbers should be numeric and reasonable length
    valid = series.dropna().apply(lambda x: str(x).strip().isdigit() and 4 <= len(str(x).strip()) <= 32)
    valid_count = valid.sum()
    total = len(series.dropna())
    
    return {
        'valid': int(valid_count),
        'invalid': int(total - valid_count),
        'percent_valid': (valid_count / total * 100) if total > 0 else 0
    }

# ============================================================
# ENHANCED REPORT GENERATION
# ============================================================
def generate_comparison_report(report_data, output_path, args):
    """
    Generate comprehensive comparison report for Trustlink files
    """
    log_info(f"Generating comparison report...", args=args)
    
    # Create detailed report
    report_lines = [
        "=" * 80,
        "TRUSTLINK/DIGIPAY DATA COMPARISON REPORT",
        f"Generated: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
        "=" * 80,
        "",
        "FILE INFORMATION",
        "-" * 40,
        f"File 1: {report_data['metadata']['first']['file_path']}",
        f"  Size: {report_data['metadata']['first']['file_size']:,} bytes",
        f"  Created: {report_data['metadata']['first']['file_ctime']}",
        f"  Modified: {report_data['metadata']['first']['file_mtime']}",
        f"  Rows: {report_data['metadata']['first']['rows']:,}",
        f"  Columns: {report_data['metadata']['first']['columns']}",
        f"  Encoding: {report_data['metadata']['first'].get('encoding', 'unknown')}",
        f"  Data Hash: {report_data['metadata']['first']['data_hash']}",
        "",
        f"File 2: {report_data['metadata']['second']['file_path']}",
        f"  Size: {report_data['metadata']['second']['file_size']:,} bytes",
        f"  Created: {report_data['metadata']['second']['file_ctime']}",
        f"  Modified: {report_data['metadata']['second']['file_mtime']}",
        f"  Rows: {report_data['metadata']['second']['rows']:,}",
        f"  Columns: {report_data['metadata']['second']['columns']}",
        f"  Encoding: {report_data['metadata']['second'].get('encoding', 'unknown')}",
        f"  Data Hash: {report_data['metadata']['second']['data_hash']}",
        "",
        "=" * 80,
        "EXECUTIVE SUMMARY",
        "=" * 80,
        "",
    ]
    
    # Executive summary
    if report_data['data_comparison']['identical']:
        report_lines.append("✓ DATASETS ARE IDENTICAL")
        report_lines.append("  No differences found between the files.")
        report_lines.append("")
    else:
        match_percent = (report_data['data_comparison']['matching_rows'] / 
                        min(report_data['metadata']['first']['rows'], 
                           report_data['metadata']['second']['rows'])) * 100
        
        report_lines.append(f"OVERALL MATCH: {match_percent:.1f}%")
        report_lines.append("")
        report_lines.append(f"Matching Rows: {report_data['data_comparison']['matching_rows']:,}")
        report_lines.append(f"Different Rows: {report_data['data_comparison']['different_rows']:,}")
        report_lines.append("")
        
        if report_data['data_comparison']['unique_to_first'] > 0:
            report_lines.append(f"Rows unique to first dataset: {report_data['data_comparison']['unique_to_first']:,}")
        
        if report_data['data_comparison']['unique_to_second'] > 0:
            report_lines.append(f"Rows unique to second dataset: {report_data['data_comparison']['unique_to_second']:,}")
        
        report_lines.append("")
        
        # Data quality assessment
        quality = report_data['quality_comparison']['overall']
        qual_color1 = "✓" if quality['first']['completeness'] > 0.95 else "⚠" if quality['first']['completeness'] > 0.90 else "✗"
        qual_color2 = "✓" if quality['second']['completeness'] > 0.95 else "⚠" if quality['second']['completeness'] > 0.90 else "✗"
        
        report_lines.append(f"Data Completeness: {qual_color1} {quality['first']['completeness']*100:.1f}% vs {qual_color2} {quality['second']['completeness']*100:.1f}%")
        report_lines.append("")
    
    # Schema differences
    schema = report_data['schema_comparison']
    if not (schema['column_count_match'] and schema['column_names_match'] and schema['row_count_match']):
        report_lines.append("SCHEMA DIFFERENCES:")
        report_lines.append("-" * 40)
        
        if not schema['row_count_match']:
            diff = abs(report_data['metadata']['first']['rows'] - report_data['metadata']['second']['rows'])
            report_lines.append(f"Row count: {report_data['metadata']['first']['rows']:,} vs {report_data['metadata']['second']['rows']:,} (difference: {diff:,})")
        
        if not schema['column_count_match']:
            report_lines.append(f"Column count: {schema['first_metadata']['columns']} vs {schema['second_metadata']['columns']}")
        
        if schema['missing_in_second']:
            report_lines.append(f"Columns missing in second: {', '.join(schema['missing_in_second'])}")
        
        if schema['missing_in_first']:
            report_lines.append(f"Columns missing in first: {', '.join(schema['missing_in_first'])}")
        
        report_lines.append("")
    
    # Data quality details
    report_lines.append("DATA QUALITY DETAILS:")
    report_lines.append("-" * 40)
    
    quality = report_data['quality_comparison']
    for col, metrics in quality['completeness'].items():
        if metrics['null_count_first'] > 0 or metrics['null_count_second'] > 0:
            report_lines.append(f"{col}:")
            report_lines.append(f"  Null values: {metrics['null_count_first']:,} vs {metrics['null_count_second']:,}")
            report_lines.append(f"  Completeness: {metrics['first']*100:.1f}% vs {metrics['second']*100:.1f}%")
    
    # Sample differences
    if report_data['data_comparison']['sample_differences']:
        report_lines.append("")
        report_lines.append("SAMPLE DIFFERENCES (first 10):")
        report_lines.append("-" * 40)
        
        for i, diff in enumerate(report_data['data_comparison']['sample_differences'][:10]):
            report_lines.append(f"Difference #{i+1} (Row {diff['row_index']}):")
            for col, details in diff['differences'].items():
                report_lines.append(f"  {col}:")
                report_lines.append(f"    First:  '{details['first']}'")
                report_lines.append(f"    Second: '{details['second']}'")
            report_lines.append("")
    
    # Recommendations
    report_lines.append("=" * 80)
    report_lines.append("RECOMMENDATIONS")
    report_lines.append("=" * 80)
    report_lines.append("")
    
    if report_data['data_comparison']['identical']:
        report_lines.append("✓ No action needed - files are identical.")
    else:
        match_percent = (report_data['data_comparison']['matching_rows'] / 
                        min(report_data['metadata']['first']['rows'], 
                           report_data['metadata']['second']['rows'])) * 100
        
        if match_percent > 99:
            report_lines.append("✓ Files are nearly identical. Minor differences may be acceptable.")
        elif match_percent > 95:
            report_lines.append("⚠ Files are highly similar. Review the differences above.")
        elif match_percent > 80:
            report_lines.append("⚠ Files have significant differences. Investigate before using.")
        else:
            report_lines.append("✗ Files are substantially different. Do not use interchangeably.")
        
        report_lines.append("")
        
        if report_data['data_comparison']['unique_to_first'] > 0:
            report_lines.append(f"• First file has {report_data['data_comparison']['unique_to_first']:,} unique rows")
        
        if report_data['data_comparison']['unique_to_second'] > 0:
            report_lines.append(f"• Second file has {report_data['data_comparison']['unique_to_second']:,} unique rows")
        
        if schema.get('missing_in_second'):
            report_lines.append(f"• Add missing columns to second file: {', '.join(schema['missing_in_second'])}")
        
        if schema.get('missing_in_first'):
            report_lines.append(f"• Add missing columns to first file: {', '.join(schema['missing_in_first'])}")
    
    # Save report
    with open(output_path, "w", encoding="utf-8") as f:
        f.write("\n".join(report_lines))
    
    # Save detailed JSON report
    json_path = output_path.replace('.txt', '_detailed.json')
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(report_data, f, indent=2, default=str)
    
    log_success(f"Comparison report saved: {output_path}", args=args)
    log_info(f"Detailed JSON report: {json_path}", args=args)
    
    return output_path, json_path

# ============================================================
# MAIN COMPARISON PIPELINE FOR TRUSTLINK FILES
# ============================================================
def run_comparison(args):
    """
    Main comparison pipeline for Trustlink/Digipay format files
    """
    log_info("=" * 80, args=args)
    log_info("TRUSTLINK/DIGIPAY DATA COMPARISON PIPELINE", args=args)
    log_info(f"Started: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}", args=args)
    log_info("=" * 80, args=args)
    log_info(f"Log file: {LOG_FILE}", args=args)
    log_info(f"File 1: {args.file1}", args=args)
    log_info(f"File 2: {args.file2}", args=args)
    log_info("=" * 80, args=args)
    
    try:
        # ---------------------------------------------------
        # Load both Trustlink format datasets
        # ---------------------------------------------------
        start_time = datetime.now()
        
        log_info("Loading first dataset...", args=args)
        df1, meta1 = load_trustlink_format_file(args.file1, args, label="First Dataset")
        
        log_info("Loading second dataset...", args=args)
        df2, meta2 = load_trustlink_format_file(args.file2, args, label="Second Dataset")
        
        load_time = datetime.now() - start_time
        log_info(f"Data loading completed in {load_time.total_seconds():.1f} seconds", args=args)
        
        # ---------------------------------------------------
        # Compare schemas
        # ---------------------------------------------------
        schema_start = datetime.now()
        schema_differences = compare_schemas(meta1, meta2, args)
        schema_time = datetime.now() - schema_start
        
        # ---------------------------------------------------
        # Compare data values
        # ---------------------------------------------------
        data_start = datetime.now()
        data_comparison = compare_data_values(df1, df2, schema_differences, args)
        data_time = datetime.now() - data_start
        
        # ---------------------------------------------------
        # Compare data quality
        # ---------------------------------------------------
        quality_start = datetime.now()
        quality_comparison = compare_data_quality(df1, df2, args)
        quality_time = datetime.now() - quality_start
        
        # ---------------------------------------------------
        # Compile all results
        # ---------------------------------------------------
        comparison_results = {
            'metadata': {
                'first': meta1,
                'second': meta2
            },
            'schema_comparison': {
                **schema_differences,
                'first_metadata': meta1,
                'second_metadata': meta2
            },
            'data_comparison': data_comparison,
            'quality_comparison': quality_comparison,
            'timing': {
                'loading': str(load_time),
                'schema_comparison': str(schema_time),
                'data_comparison': str(data_time),
                'quality_assessment': str(quality_time),
                'total': str(datetime.now() - start_time)
            },
            'comparison_timestamp': datetime.now().isoformat(),
            'pipeline_version': 'Trustlink Comparator v2.0',
            'parameters': vars(args)
        }
        
        # ---------------------------------------------------
        # Generate reports
        # ---------------------------------------------------
        report_name = args.report_name or DEFAULT_REPORT_NAME
        report_path = os.path.join(REPORT_DIR, report_name + ".txt")
        
        report_file, json_file = generate_comparison_report(
            comparison_results, report_path, args
        )
        
        # ---------------------------------------------------
        # Final assessment
        # ---------------------------------------------------
        log_info("=" * 80, args=args)
        log_info("COMPARISON COMPLETE", args=args)
        log_info("=" * 80, args=args)
        
        total_time = datetime.now() - start_time
        log_info(f"Total execution time: {total_time.total_seconds():.1f} seconds", args=args)
        
        if data_comparison['identical']:
            log_success("✓ DATASETS ARE IDENTICAL", args=args)
            log_success("  No differences found between the files.", args=args)
        else:
            match_percent = (data_comparison['matching_rows'] / 
                           min(len(df1), len(df2))) * 100 if min(len(df1), len(df2)) > 0 else 0
            
            # Color-coded assessment
            if match_percent > 99:
                log_success(f"✓ EXCELLENT MATCH: {match_percent:.3f}%", args=args)
                log_info(f"  Minor differences: {data_comparison['different_rows']:,} rows", args=args)
            elif match_percent > 95:
                log_success(f"✓ HIGH SIMILARITY: {match_percent:.1f}%", args=args)
                log_warning(f"  Differences: {data_comparison['different_rows']:,} rows", args=args)
            elif match_percent > 80:
                log_warning(f"⚠ MODERATE SIMILARITY: {match_percent:.1f}%", args=args)
                log_warning(f"  Significant differences: {data_comparison['different_rows']:,} rows", args=args)
            else:
                log_error(f"✗ LOW SIMILARITY: {match_percent:.1f}%", args=args)
                log_error(f"  Major differences: {data_comparison['different_rows']:,} rows", args=args)
            
            if data_comparison['unique_to_first'] > 0:
                log_warning(f"  • First file has {data_comparison['unique_to_first']:,} unique rows", args=args)
            
            if data_comparison['unique_to_second'] > 0:
                log_warning(f"  • Second file has {data_comparison['unique_to_second']:,} unique rows", args=args)
            
            # Show key statistics
            if 'CURRENCY_CODE' in df1.columns:
                currencies1 = df1['CURRENCY_CODE'].value_counts()
                currencies2 = df2['CURRENCY_CODE'].value_counts()
                log_info("Currency distribution:", args=args)
                for currency in ['USD', 'ZWG']:
                    if currency in currencies1 or currency in currencies2:
                        count1 = currencies1.get(currency, 0)
                        count2 = currencies2.get(currency, 0)
                        if count1 == count2:
                            log_info(f"  {currency}: {count1:,} (matches)", args=args)
                        else:
                            log_diff(f"  {currency}: {count1:,} vs {count2:,} (diff: {count1-count2:,})", args=args)
        
        log_info("", args=args)
        log_success(f"✓ Report generated: {report_file}", args=args)
        log_info(f"  Detailed JSON: {json_file}", args=args)
        log_info(f"  Log file: {LOG_FILE}", args=args)
        
        # Display quick summary
        log_info("", args=args)
        log_info("QUICK SUMMARY:", args=args)
        log_info(f"  File 1: {meta1['rows']:,} rows, {meta1['file_size']:,} bytes", args=args)
        log_info(f"  File 2: {meta2['rows']:,} rows, {meta2['file_size']:,} bytes", args=args)
        log_info(f"  Matching: {data_comparison['matching_rows']:,} rows ({match_percent:.1f}%)", args=args)
        log_info(f"  Different: {data_comparison['different_rows']:,} rows", args=args)
        
        log_info("=" * 80, args=args)
        log_success("COMPARISON PIPELINE COMPLETED SUCCESSFULLY", args=args)
        log_info("=" * 80, args=args)
        
        return comparison_results
        
    except Exception as e:
        log_error(f"Comparison pipeline failed: {str(e)}", args=args)
        import traceback
        log_error(f"Traceback: {traceback.format_exc()}", args=args)
        raise

# ============================================================
# CLI ARGPARSE
# ============================================================
def build_cli():
    parser = argparse.ArgumentParser(
        description="Trustlink/Digipay Data Comparison Pipeline",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter
    )
    
    parser.add_argument("file1", 
                       help="First Trustlink/Digipay format file to compare")
    
    parser.add_argument("file2", 
                       help="Second Trustlink/Digipay format file to compare")
    
    parser.add_argument("--report-name", type=str,
                       help="Custom report name (without extension)")
    
    parser.add_argument("--verbose", "-v", action="store_true",
                       help="Show detailed log output")
    
    parser.add_argument("--version", action="version",
                       version="Trustlink Data Comparator v2.0")
    
    return parser

# ============================================================
# ENTRYPOINT
# ============================================================
if __name__ == "__main__":
    parser = build_cli()
    args = parser.parse_args()
    
    # Validate file existence
    for file_path in [args.file1, args.file2]:
        if not os.path.exists(file_path):
            print(f"{Fore.RED}Error: File not found: {file_path}{Style.RESET_ALL}")
            sys.exit(1)
    
    try:
        results = run_comparison(args)
        sys.exit(0)
    except KeyboardInterrupt:
        print(f"\n\n{Fore.YELLOW}Comparison interrupted by user.{Style.RESET_ALL}")
        sys.exit(1)
    except Exception as e:
        print(f"\n{Fore.RED}Fatal error: {e}{Style.RESET_ALL}")
        sys.exit(1)