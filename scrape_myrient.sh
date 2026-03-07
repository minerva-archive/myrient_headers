#!/bin/bash

scrape() {
    URL=${1:-https://myrient.erista.me/files/}
    filename=$(basename "$URL")
    python3 scrape_etags.py "$URL" --output "$filename.csv" --workers 32 
}

scrape $1
