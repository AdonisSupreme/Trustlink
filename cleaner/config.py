"""
Configuration and constants for the pipeline.
"""
import os
from datetime import datetime
from pathlib import Path
from typing import Dict, Any

# Base directories
# Resolve file path to ensure PROJECT_ROOT is the repository root
PROJECT_ROOT = Path(__file__).resolve().parent.parent
INPUT_DIR = PROJECT_ROOT / "input"
OUTPUT_DIR = PROJECT_ROOT / "output"
LOG_DIR = PROJECT_ROOT / "logs"

# Ensure directories exist
INPUT_DIR.mkdir(parents=True, exist_ok=True)
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
LOG_DIR.mkdir(parents=True, exist_ok=True)

# Default filenames
TRUSTLINK_FILENAME = "TRUSTLINK.xlsx"
USD_DIGIPAY_FILENAME = "USD_DIGIPAY.xlsx"
ZWG_DIGIPAY_FILENAME = "ZWG_DIGIPAY.xlsx"

# Full paths
TRUSTLINK_PATH = INPUT_DIR / TRUSTLINK_FILENAME
USD_DIGIPAY_PATH = INPUT_DIR / USD_DIGIPAY_FILENAME
ZWG_DIGIPAY_PATH = INPUT_DIR / ZWG_DIGIPAY_FILENAME

# Output configuration
DEFAULT_OUTPUT_PREFIX = "STPLINK_AGRI_ACC"
# Default output file name (include extension) to make downstream code expectations explicit
DEFAULT_OUTPUT_NAME = f"{DEFAULT_OUTPUT_PREFIX}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.csv"

# Additional optional directories present in the project layout
# There is a top-level `map-dir` directory containing mapping utilities.
MAP_DIR = PROJECT_ROOT / "map-dir"
MAP_SCRIPT = MAP_DIR / "map_dir.py"

# Data constants
BRANCH_CODE = 1000
PRODUCT_CODE_USD = 150
PRODUCT_CODE_ZWG = 151

# Validation constants
REQUIRED_COLUMNS = ["BRANCH_CODE", "ACCOUNT_NUMBER", "ACNTS_PROD_CODE", "ACCOUNT_NAME", "CURRENCY_CODE"]
VALID_CURRENCIES = {"USD", "ZWG"}
VALID_PRODUCT_CODES = {PRODUCT_CODE_USD, PRODUCT_CODE_ZWG}

# Performance configuration
MAX_WORKERS = 12  # i5 with 12 logical cores
CHUNK_SIZE = 100000  # For memory-efficient processing
USE_ARROW = True  # Use Arrow backend for better performance

# Cleaner configuration
class Config:
    """Runtime configuration with overrides."""
    
    def __init__(self, 
                 trustlink_path: Path = None,
                 usd_path: Path = None,
                 zwg_path: Path = None,
                 output_path: Path = None,
                 skip_trustlink: bool = False,
                 dry_run: bool = False,
                 verbose: bool = False,
                 max_workers: int = MAX_WORKERS):
        
        self.trustlink_path = trustlink_path or TRUSTLINK_PATH
        self.usd_path = usd_path or USD_DIGIPAY_PATH
        self.zwg_path = zwg_path or ZWG_DIGIPAY_PATH
        self.output_path = output_path or OUTPUT_DIR / DEFAULT_OUTPUT_NAME
        self.skip_trustlink = skip_trustlink
        self.dry_run = dry_run
        self.verbose = verbose
        self.max_workers = max_workers
        
        # Ensure output directory exists
        self.output_path.parent.mkdir(parents=True, exist_ok=True)
        
    def to_dict(self) -> Dict[str, Any]:
        """Convert config to dictionary for logging."""
        return {
            "trustlink_path": str(self.trustlink_path),
            "usd_path": str(self.usd_path),
            "zwg_path": str(self.zwg_path),
            "output_path": str(self.output_path),
            "skip_trustlink": self.skip_trustlink,
            "dry_run": self.dry_run,
            "verbose": self.verbose,
            "max_workers": self.max_workers
        }