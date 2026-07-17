#!/bin/sh
# Joins the parts into dwc.dw. The order matters only for readability.
cd "$(dirname "$0")/../compiler" && cat src/00_layout.dw src/01_util.dw src/01_float.dw src/02_lexer.dw src/03_parser.dw src/04_check.dw src/06_tables.dw src/10_helpers.dw src/05_emit.dw > dwc.dw
