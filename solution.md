# SPL Mint Anomaly & Rug-Pull Radar Scorer

## Overview
This document outlines the implementation of a standalone Python 3.12 heuristic scorer designed to evaluate newly initialized SPL mint and DEX pool creation events. The scorer outputs a calibrated probability score indicating early momentum versus rug-pull risk within 15 blocks of launch.

## Implementation

### Requirements
- Python 3.12
- `requests` library for HTTP requests (install via `pip install requests`)

### Scorer Code (`scorer.py`)