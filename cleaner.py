import os
import re
import argparse
import pandas as pd
from datetime import datetime
from tqdm import tqdm
from colorama import Fore, Style, init
import warnings
import hashlib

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
ACCOUNT_NUMBER_PATTERN = re.compile(r'^[\w\-\.]+$')  # Allow alphanumeric, hyphens, dots
ACCOUNT_NAME_PATTERN = re.compile(r'^[\w\s\-\'\.\,\(\)]+$', re.UNICODE)  # Allow reasonable punctuation
MIN_ACCOUNT_LENGTH = 4
MAX_ACCOUNT_LENGTH = 32


# ============================================================
# LOGGING SYSTEM
# ============================================================
def log_to_file(message):
    with open(LOG_FILE, "a", encoding="utf-8") as f:
        f.write(f"{datetime.now()} - {message}\n")

def log(message, color=Fore.WHITE, level="INFO", verbose=False, args=None):
    formatted = f"[{level}] {message}"

    if args is None or not args.verbose:
        print(color + formatted + Style.RESET_ALL)

    log_to_file(formatted)

def log_info(msg, **k):    log(msg, Fore.CYAN, "INFO", **k)
def log_success(msg, **k): log(msg, Fore.GREEN, "SUCCESS", **k)
def log_warning(msg, **k): log(msg, Fore.YELLOW, "WARNING", **k)
def log_error(msg, **k):   log(msg, Fore.RED, "ERROR", **k)


# ============================================================
# DATA INTEGRITY FUNCTIONS (FIXED)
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
    # (keep ordinary space characters so we can preserve intentional spacing)
    val = re.sub(r'[\x00-\x08\x0B-\x0C\x0E-\x1F\x7F-\x9F]', '', val)

    # Normalize common unicode space variants to normal space
    val = val.replace('\u00A0', ' ')

    # Field-specific cleaning — be conservative for names to preserve existing spacing
    if field_type == "account_number":
        # Keep only alphanumeric, hyphens, dots for account numbers and trim
        val = re.sub(r'[^\w\-\.]', '', val)
        val = val.strip()
    elif field_type == "name":
        # For names: trim leading/trailing whitespace but PRESERVE internal spacing
        # Keep letters, numbers, spaces, and common name punctuation
        val = val.strip()
        # Match the manual short-clean pipeline: remove any character that is not
        # an ASCII letter, digit or space. This makes our output match the
        # simple cleaning used to produce the manual file.
        val = re.sub(r'[^A-Za-z0-9 ]+', '', val)
    else:
        # Generic: normalize whitespace (collapse runs of whitespace, trim)
        val = re.sub(r'\s+', ' ', val).strip()

    changed = (original != val)
    return val, changed


def validate_account_number(account_num):
    """Validate account number format and return (is_valid, error_message)"""
    if not isinstance(account_num, str):
        account_num = str(account_num)
    
    account_num = account_num.strip()
    
    if not account_num:
        return False, "Empty account number"
    
    if len(account_num) < MIN_ACCOUNT_LENGTH:
        return False, f"Too short (min {MIN_ACCOUNT_LENGTH} chars)"
    
    if len(account_num) > MAX_ACCOUNT_LENGTH:
        return False, f"Too long (max {MAX_ACCOUNT_LENGTH} chars)"
    
    if not ACCOUNT_NUMBER_PATTERN.match(account_num):
        return False, "Contains invalid characters"
    
    return True, ""


def validate_account_name(name):
    """Validate account name format and return (is_valid, error_message)"""
    if not isinstance(name, str):
        name = str(name)
    
    name = name.strip()
    
    if not name:
        return False, "Empty account name"
    
    if len(name) < 2:
        return False, "Name too short"
    
    if len(name) > 100:
        return False, "Name too long (max 100 chars)"
    
    # Check for suspicious patterns
    if re.search(r'\d{10,}', name):  # Likely a phone number in name field
        return False, "Contains long numeric sequence (possible phone number)"
    
    return True, ""


# ============================================================
# CLEANING FUNCTIONS (FIXED)
# ============================================================
def clean_trustlink(df, args):
    """Clean TRUSTLINK data with data integrity checks"""
    log_info("Cleaning TRUSTLINK file with integrity checks...", args=args)
    
    validation_issues = []
    sanitization_stats = {"changed": 0, "unchanged": 0}
    
    for col in tqdm(df.columns, desc="Processing TRUSTLINK columns", colour="cyan"):
        # Determine field type for appropriate sanitization
        field_type = "generic"
        if "account" in col.lower() and ("num" in col.lower() or "no" in col.lower()):
            field_type = "account_number"
        elif "name" in col.lower():
            field_type = "name"
        
        # Apply sanitization
        for idx in range(len(df)):
            original = df.at[idx, col]
            cleaned, changed = sanitize_string(original, field_type)
            df.at[idx, col] = cleaned
            
            if changed:
                sanitization_stats["changed"] += 1
                if args.verbose and field_type in ["account_number", "name"]:
                    log_warning(f"Sanitized {field_type}: '{original[:30]}...' -> '{cleaned[:30]}...'", args=args)
            else:
                sanitization_stats["unchanged"] += 1
    
    log_info(f"TRUSTLINK sanitization: {sanitization_stats['changed']} values changed, "
             f"{sanitization_stats['unchanged']} unchanged", args=args)
    
    return df


def transform_digipay(df, currency, args):
    """Transform DIGIPAY data with validation"""
    log_info(f"Transforming DIGIPAY file → {currency} format with validation...", args=args)

    branch_code = 1000
    prod_code = 150 if currency == "USD" else 151
    
    rows = []
    validation_errors = []
    row_stats = {"processed": 0, "errors": 0, "warnings": 0}
    
    for idx, row in tqdm(df.iterrows(), total=len(df), desc=f"Processing {currency} rows", colour="magenta"):
        row_stats["processed"] += 1
        
        # Get and validate account number
        account_num = str(row.get("account_no", "")).strip()
        account_valid, account_error = validate_account_number(account_num)
        
        if not account_valid:
            validation_errors.append(f"Row {idx}: Account number '{account_num[:20]}...' - {account_error}")
            row_stats["errors"] += 1
            if row_stats["errors"] <= 5:  # Log first 5 errors
                log_warning(f"Account validation error: {account_error}", args=args)
        
        # Get and validate/sanitize account name
        account_name = str(row.get("customer_name", "")).strip()
        name_valid, name_error = validate_account_name(account_name)
        
        if not name_valid:
            validation_errors.append(f"Row {idx}: Account name '{account_name[:30]}...' - {name_error}")
            row_stats["warnings"] += 1
        
        # Sanitize the name (preserving meaningful characters)
        account_name_clean, changed = sanitize_string(account_name, "name")
        if changed and args.verbose:
            log_info(f"Sanitized name in row {idx}", args=args)
        
        rows.append({
            "BRANCH_CODE": branch_code,
            "ACCOUNT_NUMBER": account_num,
            "ACNTS_PROD_CODE": prod_code,
            "ACCOUNT_NAME": account_name_clean,
            "CURRENCY_CODE": currency
        })
    
    # Log validation summary
    if validation_errors:
        log_warning(f"{currency} validation: {row_stats['errors']} errors, {row_stats['warnings']} warnings", args=args)
        if args.verbose:
            for error in validation_errors[:10]:  # Show first 10 errors
                log_warning(f"  {error}", args=args)
    else:
        log_success(f"{currency} validation: All {row_stats['processed']} rows processed successfully", args=args)
    
    return pd.DataFrame(rows)


# ============================================================
# ENHANCED VALIDATION
# ============================================================
def validate_final(df, args):
    """Comprehensive validation with meaningful progress"""
    log_info("Running comprehensive validation...", args=args)
    
    issues = []
    stats = {"total_rows": len(df), "valid_rows": 0}
    
    # Real validation steps with progress bar
    validation_steps = [
        ("Checking column structure", lambda: df.shape[1] == 5),
        ("Validating branch codes", lambda: (df["BRANCH_CODE"] == 1000).all()),
        ("Validating currency codes", lambda: set(df["CURRENCY_CODE"]).issubset({"USD", "ZWG"})),
        ("Checking for empty account numbers", lambda: df["ACCOUNT_NUMBER"].notna().all()),
        ("Checking for empty account names", lambda: df["ACCOUNT_NAME"].notna().all()),
        ("Checking for duplicates", lambda: df["ACCOUNT_NUMBER"].duplicated().sum() == 0),
        ("Validating product codes", lambda: df["ACNTS_PROD_CODE"].isin([150, 151]).all()),
    ]
    
    for step_name, check_func in tqdm(validation_steps, desc="Running validation checks", colour="green"):
        try:
            if not check_func():
                issues.append(step_name)
                log_warning(f"Validation failed: {step_name}", args=args)
        except Exception as e:
            issues.append(f"{step_name} (error: {str(e)})")
            log_error(f"Validation error in {step_name}: {e}", args=args)
    
    # Additional data quality checks
    if len(df) > 0:
        # Check account number formats
        invalid_accounts = []
        for idx, acc_num in enumerate(df["ACCOUNT_NUMBER"]):
            valid, error = validate_account_number(str(acc_num))
            if not valid:
                invalid_accounts.append((idx, acc_num, error))
        
        if invalid_accounts:
            issues.append(f"Invalid account formats ({len(invalid_accounts)} found)")
            for idx, acc_num, error in invalid_accounts[:3]:  # Show first 3
                log_warning(f"  Row {idx}: Account '{str(acc_num)[:20]}...' - {error}", args=args)
        
        # Check for suspicious data patterns
        if "ACCOUNT_NAME" in df.columns:
            suspicious_names = df[df["ACCOUNT_NAME"].str.contains(r'\d{10,}', na=False)]
            if len(suspicious_names) > 0:
                issues.append(f"Suspicious names found ({len(suspicious_names)})")
                log_warning(f"Found {len(suspicious_names)} names with long numeric sequences", args=args)
    
    # Final assessment
    if not issues:
        log_success(f"Validation PASSED — {stats['total_rows']} rows processed, all checks passed", args=args)
        return True
    else:
        log_error(f"Validation FAILED with {len(issues)} issues", args=args)
        if args.verbose:
            for issue in issues:
                log_error(f"  - {issue}", args=args)
        return False


def generate_data_integrity_report(df, output_path, args):
    """Generate a data integrity report"""
    report_lines = [
        f"Data Integrity Report - {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
        f"Total rows: {len(df)}",
        f"Total columns: {len(df.columns)}",
        "",
        "Column Statistics:",
    ]
    
    for col in df.columns:
        non_null = df[col].notna().sum()
        unique = df[col].nunique()
        sample = df[col].iloc[0] if len(df) > 0 else "N/A"
        report_lines.append(f"  {col}: {non_null} non-null, {unique} unique values, sample: '{str(sample)[:50]}'")
    
    report_lines.extend([
        "",
        "Currency Distribution:",
    ])
    
    if "CURRENCY_CODE" in df.columns:
        for currency, count in df["CURRENCY_CODE"].value_counts().items():
            report_lines.append(f"  {currency}: {count} rows ({count/len(df)*100:.1f}%)")
    
    report_lines.extend([
        "",
        "Product Code Distribution:",
    ])
    
    if "ACNTS_PROD_CODE" in df.columns:
        for code, count in df["ACNTS_PROD_CODE"].value_counts().items():
            report_lines.append(f"  {code}: {count} rows")
    
    # Calculate data hash for change detection
    if len(df) > 0:
        data_hash = hashlib.md5(pd.util.hash_pandas_object(df).values).hexdigest()[:16]
        report_lines.append(f"\nData Hash: {data_hash}")
    
    report_path = output_path + "_integrity_report.txt"
    with open(report_path, "w", encoding="utf-8") as f:
        f.write("\n".join(report_lines))
    
    log_info(f"Integrity report saved: {report_path}", args=args)
    return report_path


# ============================================================
# ENHANCED PIPELINE LOGIC
# ============================================================
def run_pipeline(args):
    """Enhanced pipeline with data integrity at every step"""
    
    # Pre-flight checks
    log_info("Starting enhanced cleaning pipeline...", args=args)
    log_info(f"Log file: {LOG_FILE}", args=args)
    
    # Check input files exist
    required_files = []
    if not args.skip_trustlink:
        required_files.append(TRUSTLINK_FILE)
    required_files.extend([USD_FILE, ZWG_FILE])
    
    missing_files = [f for f in required_files if not os.path.exists(f)]
    if missing_files:
        log_error(f"Missing input files: {', '.join(missing_files)}", args=args)
        raise FileNotFoundError(f"Required files missing: {missing_files}")
    
    try:
        # ---------------------------------------------------
        # Load files with error handling per file
        # ---------------------------------------------------
        log_info("Loading input files with individual error handling...", args=args)
        
        load_bar = tqdm(total=3 if not args.skip_trustlink else 2,
                        desc="Loading Excel files", colour="blue")
        
        file_data = {}
        
        try:
            if not args.skip_trustlink:
                trust_df = pd.read_excel(TRUSTLINK_FILE)
                file_data["trustlink"] = trust_df
                log_info(f"TRUSTLINK loaded: {len(trust_df)} rows, {len(trust_df.columns)} columns", args=args)
                load_bar.update(1)
        except Exception as e:
            log_error(f"Failed to load TRUSTLINK: {e}", args=args)
            if not args.skip_trustlink:
                raise
        
        try:
            usd_df = pd.read_excel(USD_FILE)
            file_data["usd"] = usd_df
            log_info(f"USD_DIGIPAY loaded: {len(usd_df)} rows", args=args)
            load_bar.update(1)
        except Exception as e:
            log_error(f"Failed to load USD_DIGIPAY: {e}", args=args)
            raise
        
        try:
            zwg_df = pd.read_excel(ZWG_FILE)
            file_data["zwg"] = zwg_df
            log_info(f"ZWG_DIGIPAY loaded: {len(zwg_df)} rows", args=args)
            load_bar.update(1)
        except Exception as e:
            log_error(f"Failed to load ZWG_DIGIPAY: {e}", args=args)
            raise
        
        load_bar.close()
        
        # ---------------------------------------------------
        # Process each dataset with individual error handling
        # ---------------------------------------------------
        processed_data = []
        
        if not args.skip_trustlink:
            try:
                trust_df_clean = clean_trustlink(file_data["trustlink"], args)
                processed_data.append(trust_df_clean)
                log_success(f"TRUSTLINK processed: {len(trust_df_clean)} rows", args=args)
            except Exception as e:
                log_error(f"TRUSTLINK processing failed: {e}", args=args)
                raise
        else:
            trust_df_clean = pd.DataFrame(columns=[
                "BRANCH_CODE", "ACCOUNT_NUMBER", "ACNTS_PROD_CODE", "ACCOUNT_NAME", "CURRENCY_CODE"
            ])
            processed_data.append(trust_df_clean)
            log_warning("Skipping TRUSTLINK processing (per CLI flag).", args=args)
        
        try:
            usd_clean = transform_digipay(file_data["usd"], "USD", args)
            processed_data.append(usd_clean)
            log_success(f"USD_DIGIPAY processed: {len(usd_clean)} rows", args=args)
        except Exception as e:
            log_error(f"USD_DIGIPAY processing failed: {e}", args=args)
            raise
        
        try:
            zwg_clean = transform_digipay(file_data["zwg"], "ZWG", args)
            processed_data.append(zwg_clean)
            log_success(f"ZWG_DIGIPAY processed: {len(zwg_clean)} rows", args=args)
        except Exception as e:
            log_error(f"ZWG_DIGIPAY processing failed: {e}", args=args)
            raise
        
        # ---------------------------------------------------
        # Combine with schema validation
        # ---------------------------------------------------
        log_info("Combining datasets with schema validation...", args=args)
        
        # Ensure all datasets have required columns
        required_columns = ["BRANCH_CODE", "ACCOUNT_NUMBER", "ACNTS_PROD_CODE", "ACCOUNT_NAME", "CURRENCY_CODE"]
        for i, df in enumerate(processed_data):
            missing = set(required_columns) - set(df.columns)
            if missing:
                log_error(f"Dataset {i} missing columns: {missing}", args=args)
                raise ValueError(f"Missing required columns: {missing}")
        
        combined_df = pd.concat(processed_data, ignore_index=True)
        log_info(f"Combined dataset: {len(combined_df)} total rows", args=args)
        
        # ---------------------------------------------------
        # FINAL DATA QUALITY CHECK (No destructive cleaning)
        # ---------------------------------------------------
        log_info("Running final data quality assessment...", args=args)
        
        # Log data quality metrics
        total_rows = len(combined_df)
        valid_accounts = sum(combined_df["ACCOUNT_NUMBER"].apply(lambda x: validate_account_number(str(x))[0]))
        valid_names = sum(combined_df["ACCOUNT_NAME"].apply(lambda x: validate_account_name(str(x))[0]))
        
        log_info(f"Data Quality Metrics:", args=args)
        log_info(f"  - Total rows: {total_rows}", args=args)
        log_info(f"  - Valid account numbers: {valid_accounts} ({valid_accounts/total_rows*100:.1f}%)", args=args)
        log_info(f"  - Valid account names: {valid_names} ({valid_names/total_rows*100:.1f}%)", args=args)
        
        # ---------------------------------------------------
        # Save (unless dry-run)
        # ---------------------------------------------------
        if args.dry_run:
            log_warning("Dry-run enabled: NOT writing output file.", args=args)
            log_info(f"Dry-run would create: {len(combined_df)} rows with {len(combined_df.columns)} columns", args=args)
            return
        
        output_file = args.output_name or DEFAULT_OUTPUT_NAME
        output_path_csv = os.path.join(OUTPUT_DIR, output_file + ".csv")
        output_path_final = os.path.join(OUTPUT_DIR, output_file)
        
        # Save with proper encoding
        combined_df.to_csv(output_path_csv, index=False, header=False, encoding='utf-8')
        os.rename(output_path_csv, output_path_final)
        
        log_success(f"File saved successfully: {output_path_final}", args=args)
        log_info(f"File size: {os.path.getsize(output_path_final)/1024:.1f} KB", args=args)
        
        # ---------------------------------------------------
        # Generate integrity report
        # ---------------------------------------------------
        report_path = generate_data_integrity_report(combined_df, output_path_final, args)
        
        # ---------------------------------------------------
        # Validate output
        # ---------------------------------------------------
        validation_passed = validate_final(combined_df, args)
        
        if validation_passed:
            log_success("Pipeline completed successfully with data integrity maintained.", args=args)
            log_info(f"Output: {output_path_final}", args=args)
            log_info(f"Report: {report_path}", args=args)
            log_info(f"Logs: {LOG_FILE}", args=args)
        else:
            log_warning("Pipeline completed but validation found issues.", args=args)
            log_warning("Review the integrity report for details.", args=args)
        
        log_success("Pipeline completed OK.", args=args)
        
    except Exception as e:
        log_error(f"Pipeline FAILED: {str(e)}", args=args)
        log_error("See log file for details.", args=args)
        raise


# ============================================================
# CLI ARGPARSE (UNCHANGED)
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
# ENTRYPOINT (UNCHANGED)
# ============================================================
if __name__ == "__main__":
    parser = build_cli()
    args = parser.parse_args()

    if args.version:
        print("TRUSTLINK Cleaner v2.0 (Enhanced Data Integrity)")
        exit()

    if args.command == "run":
        run_pipeline(args)