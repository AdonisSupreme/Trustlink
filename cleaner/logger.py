"""
Timestamped logging system with file and console output.
"""
import logging
import sys
from datetime import datetime
from pathlib import Path
from typing import Optional
from colorama import Fore, Style, init
from tqdm import tqdm
import threading

# Initialize colorama
init(autoreset=True)

class TqdmLoggingHandler(logging.Handler):
    """Logging handler that works with tqdm progress bars."""
    
    def __init__(self, level=logging.NOTSET):
        super().__init__(level)
        
    def emit(self, record):
        try:
            msg = self.format(record)
            tqdm.write(msg)
        except Exception:
            self.handleError(record)

class PipelineLogger:
    """High-performance, thread-safe logger for the pipeline."""
    
    _instance = None
    _lock = threading.Lock()
    
    def __new__(cls):
        if cls._instance is None:
            with cls._lock:
                if cls._instance is None:
                    cls._instance = super().__new__(cls)
        return cls._instance
    
    def __init__(self):
        if not hasattr(self, '_initialized'):
            self._initialized = True
            self.logger = logging.getLogger("cleaner_pipeline")
            self.logger.setLevel(logging.DEBUG)
            self.logger.handlers = []
            
            # Log file with timestamp
            log_file = Path("logs") / f"cleaner_{datetime.now().strftime('%Y%m%d_%H%M%S')}.log"
            log_file.parent.mkdir(exist_ok=True)
            
            # File handler
            file_handler = logging.FileHandler(log_file, encoding='utf-8')
            file_handler.setLevel(logging.DEBUG)
            file_formatter = logging.Formatter(
                '%(asctime)s - %(levelname)s - %(message)s',
                datefmt='%Y-%m-%d %H:%M:%S'
            )
            file_handler.setFormatter(file_formatter)
            self.logger.addHandler(file_handler)
            
            # Console handler (with color)
            console_handler = TqdmLoggingHandler()
            console_handler.setLevel(logging.INFO)
            console_formatter = ColoredFormatter('%(levelname)s - %(message)s')
            console_handler.setFormatter(console_formatter)
            self.logger.addHandler(console_handler)
            
            self.log_file = log_file
    
    def set_verbose(self, verbose: bool):
        """Toggle verbose mode."""
        console_handler = next(
            (h for h in self.logger.handlers if isinstance(h, TqdmLoggingHandler)), 
            None
        )
        if console_handler:
            console_handler.setLevel(logging.DEBUG if verbose else logging.INFO)
    
    def info(self, message: str, color: str = Fore.CYAN):
        """Log informational message."""
        self.logger.info(message)
    
    def success(self, message: str):
        """Log success message."""
        self.logger.info(f"{Fore.GREEN}✓ {message}{Style.RESET_ALL}")
    
    def warning(self, message: str):
        """Log warning message."""
        self.logger.warning(f"{Fore.YELLOW}⚠ {message}{Style.RESET_ALL}")
    
    def error(self, message: str):
        """Log error message."""
        self.logger.error(f"{Fore.RED}✗ {message}{Style.RESET_ALL}")
    
    def debug(self, message: str):
        """Log debug message."""
        self.logger.debug(f"{Fore.WHITE}{message}{Style.RESET_ALL}")
    
    def stage_start(self, stage_name: str):
        """Log the start of a pipeline stage."""
        self.info(f"{Fore.CYAN}▶ Starting: {stage_name}{Style.RESET_ALL}")
    
    def stage_complete(self, stage_name: str):
        """Log the completion of a pipeline stage."""
        self.success(f"Completed: {stage_name}")
    
    def progress_update(self, current: int, total: int, description: str = ""):
        """Update progress information."""
        if description:
            self.debug(f"Progress: {description} - {current}/{total} ({current/total*100:.1f}%)")
    
    def data_stats(self, rows: int, cols: int, source: str = ""):
        """Log data statistics."""
        source_text = f" from {source}" if source else ""
        self.info(f"Data: {rows:,} rows × {cols} columns{source_text}")
    
    def get_log_file(self) -> Path:
        """Get the path to the log file."""
        return self.log_file

class ColoredFormatter(logging.Formatter):
    """Custom formatter with colors for console output."""
    
    COLOR_MAP = {
        logging.DEBUG: Fore.WHITE,
        logging.INFO: Fore.CYAN,
        logging.WARNING: Fore.YELLOW,
        logging.ERROR: Fore.RED,
        logging.CRITICAL: logging.CRITICAL
    }
    
    def format(self, record):
        # Remove color codes from message for clean formatting
        message = super().format(record)
        
        # Add color based on level
        color = self.COLOR_MAP.get(record.levelno, Fore.WHITE)
        
        # Format: [LEVEL] message
        if record.levelno == logging.INFO and not message.startswith('✓') and not message.startswith('⚠') and not message.startswith('✗'):
            return f"{color}[INFO]{Style.RESET_ALL} {message}"
        
        return message

# Global logger instance
logger = PipelineLogger()
