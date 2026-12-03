@echo off
python -m pytest C:\Users\brenda\ss7\auto-reels\tests\test_composer.py -v --tb=short > test_output.txt 2>&1
type test_output.txt