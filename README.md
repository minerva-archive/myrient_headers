# myrient_headers

## About

TBD


## Data gathering

### Environment Setup
```
uv venv --python 3.15
source .venv/bin/activate
```

### Usage
To scrape all of myrient, simply run: 
```
scrape_myrient.sh
``` 

To scrape individual folders:

```
uv run scrape_etags.py https://myrient.erista.me/files/Miscelaneous -o miscelaneous.csv -w 32
```