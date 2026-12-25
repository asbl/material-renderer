# Hinweise zu Drittsoftware

Dieses Projekt steht unter der MIT-Lizenz (siehe `LICENSE`). Es enthält oder
verwendet folgende Drittsoftware unter eigenen Lizenzen.

## Schriften (SIL Open Font License 1.1)

Quelle: <https://github.com/google/fonts> (Commit und Prüfsummen in
`src/material_renderer/support/fonts/manifest.json`). Je Familie liegt der
Lizenztext als `OFL.txt` neben den Schriftdateien. Die statischen Instanzen
unter `src/material_renderer/support/fonts/static/` entstehen mit
`src/material_renderer/support/fonts/build_static.py` und tragen eigene Namen
(`Material...`), wie es die OFL bei Reserved Font Names verlangt; die Lizenz
liegt jeweils daneben.

| Familie | Copyright |
| --- | --- |
| Acme | Juan Pablo del Peral |
| Alice | The Alice Project Authors |
| Baloo 2 | The Baloo 2 Project Authors |
| Bangers (unverändert) | The Bangers Project Authors |
| Balsamiq Sans | The Balsamiq Sans Project Authors |
| Barlow Semi Condensed | The Barlow Project Authors |
| Bitter | The Bitter Project Authors |
| Cinzel | The Cinzel Project Authors |
| Fredoka | The Fredoka Project Authors |
| Lilita One | Juan Montoreano |
| Outfit | The Outfit Project Authors |
| Pixelify Sans | The Pixelify Sans Project Authors |
| Source Serif 4 | The Source Serif 4 Project Authors |
| Space Grotesk | The Space Grotesk Project Authors |

Die Schriften dürfen mit Software gebündelt, aber nicht allein verkauft werden.

## Mitgelieferter Code

Die Python-Module, Lua-Filter, Templates und übrigen Render-Ressourcen wurden
aus der Materialwerkstatt unter deren MIT-Lizenz übernommen; siehe `LICENSE`.
CodeMirror-, H5P- oder Excalideck-Bundles sind nicht Bestandteil dieses
Repositories.

## Python-Abhängigkeiten (werden nicht mitgeliefert)

- PyYAML (MIT), ruamel.yaml (MIT)
- PyMuPDF (AGPL-3.0, alternativ kommerziell); wer das Paket als Netzdienst
  anbietet oder weiterverteilt, muss die jeweiligen Pflichten selbst prüfen
- optional für den HTTP-Dienst: FastAPI (MIT), Uvicorn (BSD-3-Clause),
  httpx (BSD-3-Clause)
- optional für Tests: pytest (MIT)

## Laufzeitwerkzeuge (nicht mitgeliefert)

Pandoc, LaTeX, Typst, rsvg-convert und poppler (`pdftocairo`) werden vom System
bereitgestellt und unterliegen ihren jeweiligen Lizenzen. Sie werden nicht in
dieses Repository oder Wheel kopiert.
