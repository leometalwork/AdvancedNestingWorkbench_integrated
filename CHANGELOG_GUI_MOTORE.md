
## v3.3
- Import DXF: aggiunto il supporto alle entita' ELLIPSE nel parser diretto (prima un DXF con la sola ellisse risultava vuoto e ricadeva su importDXF di FreeCAD).
- Popup "Scelta fogli dal Magazzino": non compare piu' se esiste gia' un foglio di taglio (confermarlo cancellava e ricreava il foglio, lasciando orfani i pezzi gia' piazzati). Riattivabile con STOCK_POPUP_EVEN_IF_SHEET_EXISTS = True in Commands/PartCommands.py.
