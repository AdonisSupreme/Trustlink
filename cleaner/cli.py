"""
Command-line interface for the pipeline.
"""
import argparse
import sys
from pathlib import Path
from typing import Optional

from config import Config
from pipeline import DataPipeline
from logging import logger

class CLI:
    """Command-line interface handler."""
    
    @staticmethod
    def build_parser() -> argparse.ArgumentParser:
        """Build the argument parser."""
        parser = argparse.ArgumentParser(
            description="TRUSTLINK + DIGIPAY Cleaning Pipeline CLI",
            formatter_class=argparse.ArgumentDefaultsHelpFormatter
        )
        
        # Create subparsers for commands
        subparsers = parser.add_subparsers(
            dest="command",
            title="commands",
            required=True
        )
        
        # 'run' command
        run_parser = subparsers.add_parser(
            "run",
            help="Run the full cleaning pipeline",
            formatter_class=argparse.ArgumentDefaultsHelpFormatter
        )
        
        run_parser.add_argument(
            "--trustlink",
            type=Path,
            help="Path to TRUSTLINK Excel file"
        )
        
        run_parser.add_argument(
            "--usd",
            type=Path,
            help="Path to USD_DIGIPAY Excel file"
        )
        
        run_parser.add_argument(
            "--zwg",
            type=Path,
            help="Path to ZWG_DIGIPAY Excel file"
        )
        
        run_parser.add_argument(
            "--output",
            type=Path,
            help="Path for output file (directory or full path)"
        )
        
        run_parser.add_argument(
            "--skip-trustlink",
            action="store_true",
            help="Skip processing TRUSTLINK file"
        )
        
        run_parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Run pipeline without writing output file"
        )
        
        run_parser.add_argument(
            "--verbose",
            action="store_true",
            help="Enable verbose logging"
        )
        
        run_parser.add_argument(
            "--workers",
            type=int,
            default=12,
            help="Maximum number of parallel workers"
        )
        
        # 'version' command
        subparsers.add_parser(
            "version",
            help="Show pipeline version"
        )
        
        # 'config' command
        config_parser = subparsers.add_parser(
            "config",
            help="Show current configuration"
        )
        
        config_parser.add_argument(
            "--show-paths",
            action="store_true",
            help="Show all configured paths"
        )
        
        return parser
    
    @staticmethod
    def handle_run(args) -> int:
        """Handle the 'run' command."""
        try:
            # Parse output path
            output_path = None
            if args.output:
                output_path = Path(args.output)
                # If it's a directory, create filename inside it
                if output_path.is_dir():
                    from .config import DEFAULT_OUTPUT_NAME
                    output_path = output_path / DEFAULT_OUTPUT_NAME
            
            # Create configuration
            config = Config(
                trustlink_path=args.trustlink,
                usd_path=args.usd,
                zwg_path=args.zwg,
                output_path=output_path,
                skip_trustlink=args.skip_trustlink,
                dry_run=args.dry_run,
                verbose=args.verbose,
                max_workers=args.workers
            )
            
            # Run pipeline
            pipeline = DataPipeline(config)
            success = pipeline.run()
            
            # Print statistics
            stats = pipeline.get_statistics()
            
            print("\n" + "=" * 60)
            print("PIPELINE STATISTICS")
            print("=" * 60)
            
            for key, count in stats["row_counts"].items():
                print(f"{key.upper():15} {count:>12,} rows")
            
            if stats["validation"]:
                validation = stats["validation"]
                status = "PASS" if validation["is_valid"] else "FAIL"
                print(f"\nVALIDATION: {status}")
                print(f"Errors:   {validation['error_count']}")
                print(f"Warnings: {validation['warning_count']}")
            
            print(f"\nOutput: {stats['output_file']}")
            print(f"Logs:   {logger.get_log_file()}")
            print("=" * 60)
            
            return 0 if success else 1
            
        except Exception as e:
            logger.error(f"Pipeline execution failed: {str(e)}")
            return 1
    
    @staticmethod
    def handle_version(args) -> int:
        """Handle the 'version' command."""
        print("TRUSTLINK Cleaner v3.0 - High-Performance Polars Pipeline")
        print("Optimized for 8GB RAM / 12-core systems")
        print("Built with Polars for 10x+ performance gains")
        return 0
    
    @staticmethod
    def handle_config(args) -> int:
        """Handle the 'config' command."""
        from .config import (
            INPUT_DIR, OUTPUT_DIR, LOG_DIR,
            TRUSTLINK_PATH, USD_DIGIPAY_PATH, ZWG_DIGIPAY_PATH,
            DEFAULT_OUTPUT_NAME
        )
        
        print("Current Configuration:")
        print("=" * 60)
        
        print(f"\nDirectories:")
        print(f"  Input:    {INPUT_DIR}")
        print(f"  Output:   {OUTPUT_DIR}")
        print(f"  Logs:     {LOG_DIR}")
        
        if args.show_paths:
            print(f"\nFile Paths:")
            print(f"  TRUSTLINK:    {TRUSTLINK_PATH}")
            print(f"  USD_DIGIPAY:  {USD_DIGIPAY_PATH}")
            print(f"  ZWG_DIGIPAY:  {ZWG_DIGIPAY_PATH}")
            print(f"  Default Out:  {DEFAULT_OUTPUT_NAME}")
        
        print(f"\nPerformance:")
        print(f"  Max Workers: 12")
        print(f"  Chunk Size:  100,000 rows")
        print(f"  Engine:      Polars with Arrow")
        print("=" * 60)
        
        return 0
    
    @staticmethod
    def run() -> int:
        """Run the CLI."""
        parser = CLI.build_parser()
        args = parser.parse_args()
        
        # Route to appropriate handler
        if args.command == "run":
            return CLI.handle_run(args)
        elif args.command == "version":
            return CLI.handle_version(args)
        elif args.command == "config":
            return CLI.handle_config(args)
        else:
            parser.print_help()
            return 1