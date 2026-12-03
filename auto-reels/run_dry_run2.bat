@echo off
cd /d C:\Users\brenda\ss7\auto-reels
python.exe test_dry_run.py > dry_run_output.txt 2>&1
type dry_run_output.txt