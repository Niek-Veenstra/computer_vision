# Technische documentatie in LaTeX

Dit project volgt [Bloedarend/LaTeX-environment](https://github.com/Bloedarend/LaTeX-environment).
Het staat binnen de bestaande Git-repository; het is geen submodule en heeft geen eigen `.git`.

## PDF bouwen op Windows

Vereist: een LaTeX-distributie (TeX Live of MiKTeX), pdfLaTeX, BibTeX en latexmk
(inclusief de Perl-runtime die jouw distributie daarvoor nodig heeft).
De gebruikte pakketten zijn `babel` met Nederlands, `fontenc`, `inputenc`,
`lmodern`, `geometry`, `amsmath`, `graphicx`, `booktabs`, `listings`, `xcolor`,
`xurl` en `hyperref`.

Vanuit `machine_learning/`:

```powershell
.\documentation\latex\build.ps1
```

Als TeX Live niet in PATH staat, geef het pad expliciet op, bijvoorbeeld:

```powershell
.\documentation\latex\build.ps1 -Latexmk 'C:\texlive\2025\bin\windows\latexmk.exe'
```

De PDF staat in `out/technische-documentatie.pdf`. Het compilerlog wordt naar
`log/technische-documentatie.log` gekopieerd. Tussenbestanden blijven in `out/`
voor incrementele builds. Beide mappen zijn genegeerd door Git.
Het script werkt onafhankelijk van de huidige werkmap en meldt buildfouten
als fouten. Bij een mislukte build kan een eerdere PDF nog aanwezig zijn.

## Linux / WSL met de oorspronkelijke scripts

Installeer TeX Live met latexmk, Bash, GNU coreutils, grep en rsync in Linux/WSL.
Voer vanuit deze map uit:

```bash
bash ltxe.sh build
bash ltxe.sh new experiment.tex
bash ltxe.sh build experiment.tex
```

De oorspronkelijke Bash-build gebruikt shell escape en heeft andere opruim-
en foutafhandeling dan de PowerShell-build. Controleer de succesmelding en
het compilerlog; upstream geeft bij compilatiefouten niet altijd een foutcode.
`clean` verwijdert upstream-voorbeelden, inclusief `tpl/default.tex`; het is
geen opdracht voor het opruimen van buildbestanden.

## Bestanden bewerken

| Pad | Doel |
| --- | --- |
| `doc/technische-documentatie.tex` | Hoofddocument, titel en hoofdstukvolgorde |
| `inc/` | Losse hoofdstukken |
| `fig/` | Documentatiefiguren |
| `bib/references.bib` | Bronnen voor BibTeX |
| `pkg/mlreport/tex/latex/mlreport/` | Gedeelde documentstijl |
| `tpl/default.tex` | Sjabloon voor een nieuw document |
| `.ltxe/` en `ltxe.sh` | Oorspronkelijke LTXE-scripts |
| `out/` en `log/` | Gegenereerde uitvoer, niet in Git |

De eerste hoofdstukken vormen een beknopte startdocumentatie, geen volledige
code-audit. Resultaten zijn expliciet historisch waar ze uit projectnotities
komen. Werk actuele architecturen en meetresultaten per modelartefact uit.

Gebruik `\input{../inc/naam}` voor hoofdstukken en `\cite{sleutel}` voor bronnen.
Documentingangen staan direct in `doc/`; relatieve paden zijn afgestemd op
compilatie vanuit `out/`. Een nieuw document maak je op Windows zo:

```powershell
# Vanuit documentation/latex; kies een nog niet bestaande bestandsnaam.
Copy-Item tpl/default.tex doc/experiment.tex
.\build.ps1 -Document experiment.tex
```

De stijl wordt lokaal geladen; `sync` naar een persoonlijke TeX-tree is niet
nodig. Bewaar datasets, bronbeelden, annotaties en crops onder `ml_data/`.
Bewaar trainingsgrafieken bij hun run; verwijs ernaar vanuit LaTeX indien nodig.

## Herkomst

`ltxe.sh` en `.ltxe/` zijn ongewijzigd overgenomen uit commit
`b50c768ef1fd8318453a43d2bdabcc9efa23aa95` van Bloedarend/LaTeX-environment.
De PowerShell-build, stijl, sjabloon en projectinhoud zijn lokale toevoegingen.
Upstream bevatte op die commit geen LICENSE-bestand; hier wordt geen nieuwe
licentie aan die scripts toegekend.
