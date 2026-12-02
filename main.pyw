"""
Mosaic Studio - GUI専用エントリーポイント (.pyw)
Windows上でダブルクリックした際に、コンソール（黒い画面）を出さずに起動します。
"""

import sys
import main

if __name__ == "__main__":
    sys.exit(main.main())
