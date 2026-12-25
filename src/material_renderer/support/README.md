Hier liegen die Render-Support-Dateien: Lua-Filter, Typst-/LaTeX-Templates,
Fonts und freigegebene Template-Releases.

Die Filter und Templates werden vom direkten Pandoc-Build (`inv build`,
`inv preview`, Material-UI) geladen; die Projektkonfiguration `_quarto.yml`
listet sie als Projekt-Metadaten. Der fruehere `pre-render`-Hook und das
Quarto-CLI-Rendering wurden entfernt.
