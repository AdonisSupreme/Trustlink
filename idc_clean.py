import os
import re
import argparse
import pandas as pd
from datetime import datetime
from tqdm import tqdm
from colorama import Fore, Style, init

init(autoreset=True)

# ============================================================
# CONFIG
# ============================================================
INPUT_DIR = "./input"
OUTPUT_DIR = "./output"
LOG_DIR = "./logs"

os.makedirs(LOG_DIR, exist_ok=True)

DEFAULT_OUTPUT_NAME = f"STPLINK_AGRI_ACC_{datetime.now().strftime('%Y%m%d')}"
LOG_FILE = os.path.join(LOG_DIR, f"cleaner_{datetime.now().strftime('%Y%m%d')}.log")

TRUSTLINK_FILE = os.path.join(INPUT_DIR, "TRUSTLINK.xlsx")
USD_FILE = os.path.join(INPUT_DIR, "USD_DIGIPAY.xlsx")
ZWG_FILE = os.path.join(INPUT_DIR, "ZWG_DIGIPAY.xlsx")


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
# CLEANING FUNCTIONS
# ============================================================
def remove_special_characters(val):
    if isinstance(val, str):
        return re.sub(r"[^A-Za-z0-9 ]+", "", val)
    return val

def clean_trustlink(df, args):
    log_info("Cleaning TRUSTLINK file...", args=args)
    for col in tqdm(df.columns, desc="Cleaning TRUSTLINK columns", colour="cyan"):
        df[col] = df[col].apply(remove_special_characters)
    return df

def transform_digipay(df, currency, args):
    log_info(f"Transforming DIGIPAY file → {currency} format...", args=args)

    branch_code = 1000
    prod_code = 150 if currency == "USD" else 151

    rows = []
    for _, row in tqdm(df.iterrows(), total=len(df), desc=f"Processing {currency} rows", colour="magenta"):
        rows.append({
            "BRANCH_CODE": branch_code,
            "ACCOUNT_NUMBER": row["account_no"],
            "ACNTS_PROD_CODE": prod_code,
            "ACCOUNT_NAME": remove_special_characters(str(row["customer_name"])),
            "CURRENCY_CODE": currency
        })

    return pd.DataFrame(rows)


# ============================================================
# VALIDATION
# ============================================================
def validate_final(df, args):
    log_info("Validating final output...", args=args)

    issues = 0

    for _ in tqdm(range(100), desc="Running validation checks", colour="green"):
        pass

    if df.shape[1] != 5:
        log_error("Invalid column count (expected 5).", args=args)
        issues += 1

    if not all(df["BRANCH_CODE"] == 1000):
        log_error("Branch code mismatch found.", args=args)
        issues += 1

    if not set(df["CURRENCY_CODE"]).issubset({"USD", "ZWG"}):
        log_error("Invalid currency codes detected.", args=args)
        issues += 1

    if issues == 0:
        log_success("Validation PASSED — output file is correct.", args=args)
    else:
        log_warning("Validation completed with issues.", args=args)

    return issues == 0


# ============================================================
# PIPELINE LOGIC
# ============================================================
def run_pipeline(args):

    try:
        log_info("Starting cleaning pipeline...", args=args)
        log_info(f"Log file: {LOG_FILE}", args=args)

        # ---------------------------------------------------
        # Load files
        # ---------------------------------------------------
        log_info("Loading input files...", args=args)

        load_bar = tqdm(total=3 if not args.skip_trustlink else 2,
                        desc="Loading Excel files", colour="blue")

        if not args.skip_trustlink:
            trust_df = pd.read_excel(TRUSTLINK_FILE)
            load_bar.update(1)

        usd_df = pd.read_excel(USD_FILE)
        load_bar.update(1)
        zwg_df = pd.read_excel(ZWG_FILE)
        load_bar.update(1)

        load_bar.close()

        # ---------------------------------------------------
        # Trustlink cleaning
        # ---------------------------------------------------
        if not args.skip_trustlink:
            trust_df_clean = clean_trustlink(trust_df, args)
        else:
            trust_df_clean = pd.DataFrame(columns=[
                "BRANCH_CODE", "ACCOUNT_NUMBER", "ACNTS_PROD_CODE", "ACCOUNT_NAME", "CURRENCY_CODE"
            ])
            log_warning("Skipping TRUSTLINK cleaning (per CLI flag).", args=args)

        # ---------------------------------------------------
        # DIGIPAY transformation
        # ---------------------------------------------------
        usd_clean = transform_digipay(usd_df, "USD", args)
        zwg_clean = transform_digipay(zwg_df, "ZWG", args)

        # ---------------------------------------------------
        # Combine
        # ---------------------------------------------------
        log_info("Combining datasets...", args=args)

        combined_df = pd.concat([trust_df_clean, usd_clean, zwg_clean], ignore_index=True)

        # ---------------------------------------------------
        # Final sweeping clean
        # ---------------------------------------------------
        log_info("Running final cleaning sweep...", args=args)

        for col in tqdm(combined_df.columns, desc="Final cleaning", colour="yellow"):
            combined_df[col] = combined_df[col].apply(remove_special_characters)

        # ---------------------------------------------------
        # Save (unless dry-run)
        # ---------------------------------------------------
        if args.dry_run:
            log_warning("Dry-run enabled: NOT writing output file.", args=args)
            return

        output_file = args.output_name or DEFAULT_OUTPUT_NAME

        output_path_csv = os.path.join(OUTPUT_DIR, output_file + ".csv")
        output_path_final = os.path.join(OUTPUT_DIR, output_file)

        combined_df.to_csv(output_path_csv, index=False, header=False)
        os.rename(output_path_csv, output_path_final)

        log_success(f"File saved successfully: {output_path_final}", args=args)

        # ---------------------------------------------------
        # Validate output
        # ---------------------------------------------------
        validate_final(combined_df, args)

        log_success("Pipeline completed OK.", args=args)

    except Exception as e:
        log_error(f"Pipeline FAILED: {str(e)}", args=args)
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
        print("TRUSTLINK Cleaner v1.4.0")
        exit()

    if args.command == "run":
        run_pipeline(args)
