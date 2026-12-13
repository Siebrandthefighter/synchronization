# Carrier Lab · BPSK synchronization

[Download the Python 3.13 GUI and source ZIP](./carrier-sync.zip?raw=true) · [Setup and experiments](./carrier-sync/README.md)

Extract the ZIP, open a terminal inside `carrier-sync`, and run with Python 3.13:

```sh
python -m pip install -r requirements.txt
python gui.py
```

The GUI opens in your browser. Choose **50 MHz carrier** to compare
square-law and Costas waveforms, or **Frequency step → Tracking** to see how
the two receivers react. Change parameters with the sliders or type exact
values. The original command-line version is included.
