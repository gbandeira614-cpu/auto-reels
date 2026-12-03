@echo off
cd /d C:\Users\brenda\ss7\auto-reels
python -m pytest tests%1 tests%2 tests%3 -v --tb=short