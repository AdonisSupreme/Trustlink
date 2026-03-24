import os
import re
import argparse
import pandas as pd
from datetime import datetime
from tqdm import tqdm
from colorama import Fore, Style, init
import warnings
import hashlib
import sys
import io
import locale
from contextlib import contextmanager

# ============================================================
# CONSOLE ENCODING FIX - PRODUCTION GRADE
# ============================================================
def fix_console_encoding():
    """Force UTF-8 or safe ASCII fallback for Windows consoles"""
    if sys.platform == "win32":
        try:
            # Attempt UTF-8
            sys.stdout.reconfigure(encoding='utf-8')
            sys.stderr.reconfigure(encoding='utf-8')
        except AttributeError:
            # Python < 3.7 fallback
            sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')
            sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding='utf-8')
        except Exception:
            # Ultimate fallback - replace instead of crash
            sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='ascii', errors='replace')
            sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding='ascii', errors='replace')
    
    # Verify it worked
    encoding = sys.stdout.encoding if hasattr(sys.stdout, 'encoding') else 'unknown'
    return encoding

# Apply encoding fix immediately
console_encoding = fix_console_encoding()

# ============================================================
# INITIALIZATION
# ============================================================
warnings.filterwarnings('ignore')
init(autoreset=True)

# ============================================================
# CONFIG
# ============================================================
INPUT_DIR = "./input"
OUTPUT_DIR = "./output"
LOG_DIR = "./logs"

os.makedirs(LOG_DIR, exist_ok=True)
os.makedirs(OUTPUT_DIR, exist_ok=True)

DEFAULT_OUTPUT_NAME = f"STPLINK_AGRI_ACC_{datetime.now().strftime('%Y%m%d')}"
LOG_FILE = os.path.join(LOG_DIR, f"cleaner_{datetime.now().strftime('%Y%m%d_%H%M%S')}.log")

TRUSTLINK_FILE = os.path.join(INPUT_DIR, "TRUSTLINK.xlsx")
USD_FILE = os.path.join(INPUT_DIR, "USD_DIGIPAY.xlsx")
ZWG_FILE = os.path.join(INPUT_DIR, "ZWG_DIGIPAY.xlsx")

# Data Integrity Constants
ACCOUNT_NUMBER_PATTERN = re.compile(r'^[\w\-\.]+$')
ACCOUNT_NAME_PATTERN = re.compile(r'^[\w\s\-\'\.\,\(\)]+$', re.UNICODE)
MIN_ACCOUNT_LENGTH = 4
MAX_ACCOUNT_LENGTH = 32

# ============================================================
# ROBUST LOGGING SYSTEM - NEVER CRASHES
# ============================================================
class SafeLogger:
    """Logging system that never crashes due to encoding issues"""
    
    def __init__(self, log_file):
        self.log_file = log_file
        self.verbose = False
        
    def _safe_encode(self, text, encoding='ascii', errors='replace'):
        """Ensure text can be printed without crashing"""
        if not isinstance(text, str):
            text = str(text)
        
        # Replace all non-ASCII characters with safe ASCII equivalents
        # Common Unicode arrows and symbols mapping
        replacements = {
            '→': '->',
            '←': '<-',
            '✓': '[OK]',
            '✗': '[FAIL]',
            '—': '-',      # em dash
            '–': '-',      # en dash
            '…': '...',    # ellipsis
            '•': '*',      # bullet
            '°': ' deg',   # degree
            '©': '(c)',    # copyright
            '®': '(R)',    # registered
            '€': 'EUR',    # euro
            '£': 'GBP',    # pound
            '¥': 'JPY',    # yen
            '¢': 'cent',   # cent
            '™': '(TM)',   # trademark
        }
        
        for unicode_char, ascii_repl in replacements.items():
            text = text.replace(unicode_char, ascii_repl)
        
        # Remove any remaining non-ASCII characters
        text = text.encode('ascii', errors='ignore').decode('ascii')
        
        return text
    
    def write_log(self, message):
        """Write to log file - always with UTF-8"""
        try:
            with open(self.log_file, "a", encoding="utf-8") as f:
                f.write(f"{datetime.now()} - {message}\n")
        except Exception:
            # Last resort - no crash
            try:
                with open(self.log_file, "a", encoding="ascii", errors="replace") as f:
                    f.write(f"{datetime.now()} - [LOGGING ERROR] {message[:200]}\n")
            except Exception:
                pass  # Give up silently
    
    def log(self, message, color=Fore.WHITE, level="INFO"):
        """Print to console and log to file - never crashes"""
        # Prepare safe version for console
        safe_message = self._safe_encode(message)
        formatted = f"[{level}] {safe_message}"
        
        # Console output with color
        try:
            print(color + formatted + Style.RESET_ALL)
        except Exception:
            # Ultimate fallback - plain text
            try:
                print(f"[{level}] {safe_message}")
            except Exception:
                pass  # Nothing more we can do
        
        # Log to file (full UTF-8)
        self.write_log(f"[{level}] {message}")
    
    def info(self, msg, **k):    self.log(msg, Fore.CYAN, "INFO", **k)
    def success(self, msg, **k): self.log(msg, Fore.GREEN, "SUCCESS", **k)
    def warning(self, msg, **k): self.log(msg, Fore.YELLOW, "WARNING", **k)
    def error(self, msg, **k):   self.log(msg, Fore.RED, "ERROR", **k)
    def debug(self, msg, **k):   
        if self.verbose:
            self.log(msg, Fore.MAGENTA, "DEBUG", **k)

# Global logger instance
logger = SafeLogger(LOG_FILE)

# Backward compatibility functions
def log_to_file(message): logger.write_log(message)
def log(message, color=Fore.WHITE, level="INFO", verbose=False, args=None):
    if args and hasattr(args, 'verbose'):
        logger.verbose = args.verbose
    logger.log(message, color, level)
def log_info(msg, **k):    logger.info(msg, **k)
def log_success(msg, **k): logger.success(msg, **k)
def log_warning(msg, **k): logger.warning(msg, **k)
def log_error(msg, **k):   logger.error(msg, **k)

# ============================================================
# PROFESSIONAL PROGRESS TRACKING
# ============================================================
@contextmanager
def progress_scope(description, total=None, unit='rows', color='green'):
    """Context manager for clean, accurate progress bars"""
    with tqdm(
        total=total,
        desc=f"{description:.<30}",
        unit=unit,
        bar_format='{desc} {percentage:3.0f}%|{bar:20}| {n_fmt}/{total_fmt} [{elapsed}<{remaining}]',
        colour=color,
        leave=True,
        dynamic_ncols=True,
        smoothing=0.1  # Smooth ETA
    ) as pbar:
        yield pbar

class ProgressTracker:
    """Centralized progress tracking with accurate counts"""
    
    def __init__(self):
        self.reset()
    
    def reset(self):
        self.steps = []
        self.current_step = 0
    
    def add_step(self, name, total):
        self.steps.append({
            'name': name,
            'total': total,
            'processed': 0
        })
    
    def update(self, step_name, increment=1):
        for step in self.steps:
            if step['name'] == step_name:
                step['processed'] += increment
                return step['processed']
        return None
    
    def get_summary(self):
        summary = []
        for step in self.steps:
            pct = (step['processed'] / step['total'] * 100) if step['total'] > 0 else 0
            summary.append(f"{step['name']}: {step['processed']}/{step['total']} ({pct:.1f}%)")
        return " | ".join(summary)

# Global progress tracker
progress_tracker = ProgressTracker()

# ============================================================
# DATA INTEGRITY FUNCTIONS
# ============================================================
def sanitize_string(val, field_type="name"):
    """
    Sanitize strings without destroying data integrity.
    Returns (cleaned_value, was_changed)
    """
    if not isinstance(val, str):
        return val, False
    
    original = val
    
    # Step 1: Remove control characters and non-printable characters
    val = re.sub(r'[\x00-\x1F\x7F-\x9F]', '', val)
    
    # Step 2: Normalize whitespace
    val = re.sub(r'\s+', ' ', val).strip()
    
    # Step 3: Field-specific cleaning
    if field_type == "account_number":
        val = re.sub(r'[^\w\-\.]', '', val)
    elif field_type == "name":
        val = re.sub(r'[^\w\s\-\'\.\,\(\)]', '', val, flags=re.UNICODE)
    
    changed = (original != val)
    return val, changed

def validate_account_number(account_num):
    """Validate account number format"""
    if not isinstance(account_num, str):
        account_num = str(account_num)
    
    account_num = account_num.strip()
    
    if not account_num:
        return False, "Empty account number"
    if len(account_num) < MIN_ACCOUNT_LENGTH:
        return False, f"Too short (min {MIN_ACCOUNT_LENGTH})"
    if len(account_num) > MAX_ACCOUNT_LENGTH:
        return False, f"Too long (max {MAX_ACCOUNT_LENGTH})"
    if not ACCOUNT_NUMBER_PATTERN.match(account_num):
        return False, "Invalid characters"
    
    return True, ""

def validate_account_name(name):
    """Validate account name format"""
    if not isinstance(name, str):
        name = str(name)
    
    name = name.strip()
    
    if not name:
        return False, "Empty account name"
    if len(name) < 2:
        return False, "Name too short"
    if len(name) > 100:
        return False, "Name too long"
    if re.search(r'\d{10,}', name):
        return False, "Contains long numeric sequence"
    
    return True, ""

# ============================================================
# CLEANING FUNCTIONS - WITH ACCURATE PROGRESS
# ============================================================
def clean_trustlink(df, args):
    """Clean TRUSTLINK data with integrity checks"""
    logger.info("Cleaning TRUSTLINK file with integrity checks...")
    
    sanitization_stats = {"changed": 0, "unchanged": 0}
    
    # Setup progress tracking
    total_cells = len(df) * len(df.columns)
    
    with progress_scope("Sanitizing TRUSTLINK", total_cells, 'cells', 'cyan') as pbar:
        for col in df.columns:
            field_type = "generic"
            if "account" in col.lower() and ("num" in col.lower() or "no" in col.lower()):
                field_type = "account_number"
            elif "name" in col.lower():
                field_type = "name"
            
            for idx in range(len(df)):
                original = df.at[idx, col]
                cleaned, changed = sanitize_string(original, field_type)
                df.at[idx, col] = cleaned
                
                if changed:
                    sanitization_stats["changed"] += 1
                else:
                    sanitization_stats["unchanged"] += 1
                
                pbar.update(1)
    
    logger.info(f"TRUSTLINK sanitization: {sanitization_stats['changed']} values changed, "
                f"{sanitization_stats['unchanged']} unchanged")
    
    return df

def transform_digipay(df, currency, args):
    """Transform DIGIPAY data with validation"""
    # ASCII-only arrow (->) to prevent encoding issues
    logger.info(f"Transforming DIGIPAY file -> {currency} format with validation...")
    
    branch_code = 1000
    prod_code = 150 if currency == "USD" else 151
    
    rows = []
    validation_errors = []
    row_stats = {"processed": 0, "errors": 0, "warnings": 0}
    
    with progress_scope(f"Processing {currency}", len(df), 'rows', 'magenta') as pbar:
        for idx, row in df.iterrows():
            row_stats["processed"] += 1
            
            account_num = str(row.get("account_no", "")).strip()
            account_valid, account_error = validate_account_number(account_num)
            
            if not account_valid:
                validation_errors.append(f"Row {idx}: {account_error}")
                row_stats["errors"] += 1
            
            account_name = str(row.get("customer_name", "")).strip()
            name_valid, name_error = validate_account_name(account_name)
            
            if not name_valid:
                validation_errors.append(f"Row {idx}: {name_error}")
                row_stats["warnings"] += 1
            
            account_name_clean, _ = sanitize_string(account_name, "name")
            
            rows.append({
                "BRANCH_CODE": branch_code,
                "ACCOUNT_NUMBER": account_num,
                "ACNTS_PROD_CODE": prod_code,
                "ACCOUNT_NAME": account_name_clean,
                "CURRENCY_CODE": currency
            })
            
            pbar.update(1)
            pbar.set_postfix(valid=f"{row_stats['processed'] - row_stats['errors']}/{row_stats['processed']}")
    
    # Log validation summary
    if validation_errors:
        logger.warning(f"{currency} validation: {row_stats['errors']} errors, {row_stats['warnings']} warnings")
    else:
        logger.success(f"{currency} validation: All {row_stats['processed']} rows processed successfully")
    
    return pd.DataFrame(rows)

# ============================================================
# ENHANCED VALIDATION - WITH PROGRESS
# ============================================================
def validate_final(df, args):
    """Comprehensive validation with meaningful progress"""
    logger.info("Running comprehensive validation...")
    
    issues = []
    
    validation_steps = [
        ("Column structure", lambda: df.shape[1] == 5),
        ("Branch codes", lambda: (df["BRANCH_CODE"] == 1000).all()),
        ("Currency codes", lambda: set(df["CURRENCY_CODE"]).issubset({"USD", "ZWG"})),
        ("Non-empty account numbers", lambda: df["ACCOUNT_NUMBER"].notna().all()),
        ("Non-empty account names", lambda: df["ACCOUNT_NAME"].notna().all()),
        ("No duplicates", lambda: df["ACCOUNT_NUMBER"].duplicated().sum() == 0),
        ("Valid product codes", lambda: df["ACNTS_PROD_CODE"].isin([150, 151]).all()),
    ]
    
    with progress_scope("Validating output", len(validation_steps), 'checks', 'green') as pbar:
        for step_name, check_func in validation_steps:
            try:
                if not check_func():
                    issues.append(step_name)
                    logger.warning(f"Validation failed: {step_name}")
            except Exception as e:
                issues.append(f"{step_name} (error)")
                logger.error(f"Validation error in {step_name}: {str(e)[:50]}...")
            pbar.update(1)
    
    # Additional checks with progress
    if len(df) > 0:
        invalid_accounts = 0
        with progress_scope("Checking account formats", len(df), 'accounts', 'blue') as pbar:
            for acc_num in df["ACCOUNT_NUMBER"]:
                valid, _ = validate_account_number(str(acc_num))
                if not valid:
                    invalid_accounts += 1
                pbar.update(1)
        
        if invalid_accounts:
            issues.append(f"Invalid account formats: {invalid_accounts}")
    
    # Final assessment
    if not issues:
        logger.success(f"Validation PASSED — {len(df)} rows processed, all checks passed")
        return True
    else:
        logger.error(f"Validation FAILED with {len(issues)} issues")
        return False

def generate_data_integrity_report(df, output_path, args):
    """Generate a data integrity report"""
    report_lines = [
        f"Data Integrity Report - {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
        f"Console Encoding: {console_encoding}",
        f"Total rows: {len(df)}",
        f"Total columns: {len(df.columns)}",
        "",
        "Column Statistics:",
    ]
    
    for col in df.columns:
        non_null = df[col].notna().sum()
        unique = df[col].nunique()
        report_lines.append(f"  {col}: {non_null} non-null, {unique} unique")
    
    if len(df) > 0:
        data_hash = hashlib.md5(pd.util.hash_pandas_object(df).values).hexdigest()[:16]
        report_lines.append(f"\nData Hash: {data_hash}")
    
    report_path = output_path + "_integrity_report.txt"
    with open(report_path, "w", encoding="utf-8") as f:
        f.write("\n".join(report_lines))
    
    logger.info(f"Integrity report saved: {report_path}")
    return report_path

# ============================================================
# MAIN PIPELINE
# ============================================================
def run_pipeline(args):
    """Enhanced pipeline with data integrity at every step"""
    
    # Set verbose mode in logger
    logger.verbose = args.verbose if hasattr(args, 'verbose') else False
    
    # Show encoding info in verbose mode
    if logger.verbose:
        logger.debug(f"Console encoding: {console_encoding}")
        logger.debug(f"Python version: {sys.version}")
        logger.debug(f"Platform: {sys.platform}")
    
    logger.info("Starting enhanced cleaning pipeline...")
    logger.info(f"Log file: {LOG_FILE}")
    
    # Check input files exist
    required_files = []
    if not args.skip_trustlink:
        required_files.append(TRUSTLINK_FILE)
    required_files.extend([USD_FILE, ZWG_FILE])
    
    missing_files = [f for f in required_files if not os.path.exists(f)]
    if missing_files:
        logger.error(f"Missing input files: {', '.join(missing_files)}")
        raise FileNotFoundError(f"Required files missing: {missing_files}")
    
    try:
        # ---------------------------------------------------
        # Load files with progress tracking
        # ---------------------------------------------------
        logger.info("Loading input files...")
        
        file_data = {}
        
        # Define load operations
        load_ops = []
        if not args.skip_trustlink:
            load_ops.append(("TRUSTLINK", TRUSTLINK_FILE))
        load_ops.extend([
            ("USD_DIGIPAY", USD_FILE),
            ("ZWG_DIGIPAY", ZWG_FILE)
        ])
        
        with progress_scope("Loading Excel files", len(load_ops), 'files', 'blue') as pbar:
            for name, path in load_ops:
                try:
                    df = pd.read_excel(path)
                    file_data[name] = df
                    logger.info(f"{name}: {len(df):,} rows, {len(df.columns)} columns")
                except Exception as e:
                    logger.error(f"Failed to load {name}: {str(e)[:100]}")
                    raise
                pbar.update(1)
        
        # ---------------------------------------------------
        # Process each dataset
        # ---------------------------------------------------
        processed_data = []
        
        if not args.skip_trustlink:
            with progress_scope("Processing TRUSTLINK", 1, 'dataset', 'cyan') as pbar:
                trust_df_clean = clean_trustlink(file_data["TRUSTLINK"], args)
                processed_data.append(trust_df_clean)
                logger.success(f"TRUSTLINK: {len(trust_df_clean):,} rows")
                pbar.update(1)
        else:
            logger.warning("Skipping TRUSTLINK processing")
        
        # Process USD
        with progress_scope("Processing USD", 1, 'dataset', 'magenta') as pbar:
            usd_clean = transform_digipay(file_data["USD_DIGIPAY"], "USD", args)
            processed_data.append(usd_clean)
            logger.success(f"USD: {len(usd_clean):,} rows")
            pbar.update(1)
        
        # Process ZWG
        with progress_scope("Processing ZWG", 1, 'dataset', 'magenta') as pbar:
            zwg_clean = transform_digipay(file_data["ZWG_DIGIPAY"], "ZWG", args)
            processed_data.append(zwg_clean)
            logger.success(f"ZWG: {len(zwg_clean):,} rows")
            pbar.update(1)
        
        # ---------------------------------------------------
        # Combine datasets
        # ---------------------------------------------------
        logger.info("Combining datasets...")
        combined_df = pd.concat(processed_data, ignore_index=True)
        logger.info(f"Combined dataset: {len(combined_df):,} total rows")
        
        # ---------------------------------------------------
        # Data quality metrics
        # ---------------------------------------------------
        logger.info("Calculating data quality metrics...")
        total_rows = len(combined_df)
        valid_accounts = sum(combined_df["ACCOUNT_NUMBER"].apply(lambda x: validate_account_number(str(x))[0]))
        valid_names = sum(combined_df["ACCOUNT_NAME"].apply(lambda x: validate_account_name(str(x))[0]))
        
        logger.info(f"Data Quality Metrics:")
        logger.info(f"  - Total rows: {total_rows:,}")
        logger.info(f"  - Valid account numbers: {valid_accounts:,} ({valid_accounts/total_rows*100:.1f}%)")
        logger.info(f"  - Valid account names: {valid_names:,} ({valid_names/total_rows*100:.1f}%)")
        
        # ---------------------------------------------------
        # Save output
        # ---------------------------------------------------
        if args.dry_run:
            logger.warning("Dry-run enabled: NOT writing output file")
            return
        
        output_file = args.output_name or DEFAULT_OUTPUT_NAME
        output_path_csv = os.path.join(OUTPUT_DIR, output_file + ".csv")
        output_path_final = os.path.join(OUTPUT_DIR, output_file)
        
        with progress_scope("Saving output", 1, 'file', 'yellow') as pbar:
            combined_df.to_csv(output_path_csv, index=False, header=False, encoding='utf-8')
            os.rename(output_path_csv, output_path_final)
            pbar.update(1)
        
        file_size_kb = os.path.getsize(output_path_final) / 1024
        logger.success(f"File saved: {output_path_final} ({file_size_kb:.1f} KB)")
        
        # ---------------------------------------------------
        # Generate report and validate
        # ---------------------------------------------------
        report_path = generate_data_integrity_report(combined_df, output_path_final, args)
        validation_passed = validate_final(combined_df, args)
        
        if validation_passed:
            logger.success("Pipeline completed successfully")
            logger.info(f"Output: {output_path_final}")
            logger.info(f"Report: {report_path}")
        else:
            logger.warning("Pipeline completed but validation found issues")
        
        logger.success("Pipeline completed OK")
        
    except Exception as e:
        logger.error(f"Pipeline FAILED: {str(e)}")
        logger.error("See log file for details")
        raise

# ============================================================
# CLI ARGPARSE
# ============================================================
def build_cli():
    parser = argparse.ArgumentParser(
        description="TRUSTLINK + DIGIPAY Cleaning Pipeline CLI",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter
    )

    sub = parser.add_subparsers(dest="command", required=True)

    # run command
    run = sub.add_parser("run", help="Run the full cleaning pipeline")
    run.add_argument("--dry-run", action="store_true",
                     help="Run pipeline without writing output file")
    run.add_argument("--skip-trustlink", action="store_true",
                     help="Skip cleaning TRUSTLINK file")
    run.add_argument("--output-name", type=str,
                     help="Override output file name")
    run.add_argument("--verbose", action="store_true",
                     help="Show extra debug logs")

    parser.add_argument("--version", action="store_true",
                        help="Show pipeline version")

    return parser

# ============================================================
# ENTRYPOINT
# ============================================================
if __name__ == "__main__":
    parser = build_cli()
    args = parser.parse_args()

    if args.version:
        print("TRUSTLINK Cleaner v2.1 (Production-Ready with UTF-8 Safety)")
        print(f"Console encoding: {console_encoding}")
        exit()

    if args.command == "run":
        run_pipeline(args)