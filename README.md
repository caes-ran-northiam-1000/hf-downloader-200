# HF Downloader 200

A simplified Hugging Face model downloader with PySide6 GUI. Provides a tree-based interface for browsing and downloading Hugging Face models and datasets.

## Table of Contents

- [Overview](#overview)
- [Features](#features)
- [Prerequisites](#prerequisites)
- [Installation](#installation)
- [Quick Start](#quick-start)
- [Usage](#usage)
- [Architecture](#architecture)
- [Troubleshooting](#troubleshooting)
- [License](#license)
- [Contributing](#contributing)

## Overview

HF Downloader 200 is a desktop application for downloading models and datasets from the Hugging Face Hub. It features a tree-based file browser, progress tracking, and support for both public and gated repositories.

### Key Characteristics

- **PySide6 GUI**: Qt-based desktop interface
- **Tree view**: Hierarchical display of repository files
- **Progress tracking**: Real-time download progress with tqdm
- **Token support**: Access token for gated/private repositories
- **Resume support**: Skip already downloaded files
- **User-friendly**: Helpful error messages with hints

## Features

### Repository Browsing

- **List files**: Browse all files in a repository
- **Tree view**: Hierarchical display with file sizes
- **Repo types**: Support for models and datasets
- **Revision selection**: Choose specific branches/tags

### Download Management

- **Selective download**: Choose specific files to download
- **Progress bars**: Per-file progress tracking
- **Skip existing**: Skip already downloaded files
- **Overall progress**: Total progress across all files

### Authentication

- **Access tokens**: Support for Hugging Face access tokens
- **Gated repos**: Download from gated repositories
- **Private repos**: Access private repositories with token

## Prerequisites

- **Python**: 3.10 or higher
- **PySide6**: 6.6 or higher
- **huggingface_hub**: Latest version
- **tqdm**: Progress bars

## Installation

### From Source

```bash
cd hf_downloader_200
python -m venv .venv
source .venv/bin/activate  # On Windows: .venv\Scripts\activate
pip install PySide6 "huggingface_hub>=0.25" tqdm
python main.py
```

### Requirements

```bash
pip install PySide6 "huggingface_hub>=0.25" tqdm
```

## Quick Start

### Launch the Application

```bash
python main.py
```

### Download a Model

1. Enter repository ID (e.g., `meta-llama/Llama-2-7b`)
2. Select repo type (Model or Dataset)
3. (Optional) Enter revision (default: main)
4. (Optional) Enter access token for gated models
5. Click "List Files"
6. Select files in the tree view
7. Choose output directory
8. Click "Download"

## Usage

### Repository Information

- **Repository ID**: Hugging Face repo in format `org/name` or just `name`
- **Repo Type**: Choose between Model or Dataset
- **Revision**: Branch, tag, or commit hash (default: main)
- **Access Token**: Optional token for gated/private repos

### File Selection

- **Tree view**: Shows all files in the repository
- **Checkboxes**: Select files to download
- **File sizes**: Displayed in human-readable format
- **Select All**: Checkbox to select/deselect all files

### Download

- **Output Directory**: Choose where to save files
- **Progress**: Shows per-file and overall progress
- **Skip existing**: Already downloaded files are skipped
- **Log**: Shows download log with status messages

## Architecture

### Components

| Component | Purpose |
|-----------|---------|
| `ListWorker` | QThread for listing repository files |
| `DownloadWorker` | QThread for downloading files |
| `MainWindow` | Main GUI with tree view and controls |
| `Helpers` | Utility functions (human_size, friendly_error) |

### Threading

- **List operation**: Runs in background thread
- **Download operation**: Runs in background thread
- **Progress updates**: Via Qt signals
- **Cancellation**: Support for canceling operations

### Error Handling

- **Friendly errors**: User-friendly error messages with hints
- **401 Unauthorized**: Token invalid or missing
- **403 Forbidden**: Gated repo, accept terms on HF website
- **404 Not Found**: Check repo ID, repo type, revision

## Troubleshooting

### "401 Unauthorized"

- Your access token is invalid or expired
- Check your token at https://huggingface.co/settings/tokens

### "403 Forbidden"

- This repo may be gated
- Accept the terms on the Hugging Face website
- Use a token with read access

### "404 Not Found"

- Check the repo ID format (e.g., `org/name`)
- Verify repo type (Model vs Dataset)
- Check revision (some repos may not have 'main' branch)
- For private repos, ensure token has access

### Download fails partway

- Check your internet connection
- Some repos may have rate limits
- Try downloading files individually

### Token not working

- Ensure token has "read" permission
- Copy token from Hugging Face settings
- Don't include "hf_" prefix in token field (app adds it)

## License

[Add license information here]

## Contributing

Contributions are welcome!

### Getting Started

1. Fork the repository
2. Create a feature branch
3. Make your changes
4. Test with various repositories
5. Submit a pull request
