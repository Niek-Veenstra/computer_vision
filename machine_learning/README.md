# Machine learning voor wiskundesymbolen

De [LaTeX-documentatie](../documentation/README.md) bevat een technisch
startdocument met losse hoofdstukken en buildinstructies voor Windows en Linux.

## Offline dashboardrapport

Een zelfstandig te openen [HTML-rapport van 9 december 2026](documentation/offline_dashboard/20261209-132741/index.html)
bevat opgeslagen CNN-, YOLO- en spatial-relationresultaten en datasetanalyses.
Download het bestand en open het lokaal; GitHub toont HTML niet als dashboard.
Alle grafieken zijn ingebed. De [ZIP](documentation/offline_dashboard/20261209-132741.zip)
bevat ook `data.json` met de brongegevens en een broninventaris met checksums.

Maak een nieuwe momentopname vanuit `machine_learning/` met:

```powershell
python -m reporting.export_dashboard
```

Dit leest lokale runbestanden en aanwezige datasets, zonder opnieuw te trainen
of modellen te evalueren. Historische runmetadata en actuele datasetanalyse
worden apart getoond. Iedere export krijgt een nieuwe map onder
`documentation/offline_dashboard/`; ontbrekende historische resultaten worden
als ontbrekend aangegeven. Het rapport neemt geen actieve dashboardselectie over.

Dit project bevat drie modelonderdelen voor beelden met wiskundige symbolen:

1. Een **YOLO11n-detector** vindt symbolen in een afbeelding. De detectiedataset heeft één klasse: `symbol`.
2. Een **eigen CNN-classificatiemodel** herkent uitgesneden symbolen. De oorspronkelijke modellen hebben 15 klassen: `*`, `+`, `-`, `/`, `0` tot en met `9` en `=`. De deploymentbundel `cnn-v1-extra-pool-20261207-150258-983109` heeft 16 klassen, inclusief `square_root`.
3. Een **spatial-relation MLP** herkent `RIGHT`, `SUPERSCRIPT` en `NONE` tussen symboolparen op basis van geometrische features.

De modellen hebben aparte datasets en scripts. De detector levert begrenzingskaders; de classifier werkt op losse uitsneden. De dashboardtab **End-to-end** voert detector en classifier achter elkaar uit. De scannerclient in `../ai-scanner-client/` bevat de toepassing voor herkenning en expressieopbouw.

De [spatial-relation-documentatie](documentation/spatial_relation.md) beschrijft
de interfaces en training. Opgeslagen MLP-runs staan in `runs/spatial_relation/`.

## Starten vanuit een verse clone

Installeer eerst de Python-omgeving zoals hieronder beschreven en start daarna
het dashboard vanuit `machine_learning/`. Gedateerde classifierdatasets en
CNN-dashboardruns staan bewust buiten Git. Importeer via **Dataset** een
YOLO-with-images-export of gebruik bijvoorbeeld de meegeleverde export:

```powershell
python -m dataset.util.import_symbol_dataset ml_data/exports/project-1-at-2026-11-25-11-17-05-local.zip
python -m streamlit run src/symbol_classifier/dashboard.py
```

De import genereert een nieuwe gedateerde dataset met crops. Dit reconstrueert
niet automatisch de exacte dataset van een later getraind model. Gebruik voor
reproductie van gerapporteerde scores de oorspronkelijke datasetversie en split.

De meegeleverde CNN-bundels staan onder `runs/deployments/`, met model,
klassemapping en manifest bij elkaar. De dashboardmodelselector ontdekt alleen
de lokale baseline en `runs/models/*/*/final.keras`; deploymentbundels verschijnen
daar niet automatisch. Voor dashboardevaluatie is de bijbehorende trainingsrun
nodig, of een nieuwe training op een expliciet gekozen dataset. De historische
`symbol_classifier_final.keras` wordt niet meegeleverd en was bij de controle
van 9 december 2026 ook lokaal afwezig.

De oudere YOLO-voorbeelden hieronder gebruiken `ml_data/dataset_yolo/`, een
historische datasetlocatie die momenteel ontbreekt. Maak voor nieuw gebruik
een gedateerde detectiedataset via de YOLO-tab en gebruik diens `dataset.yaml`.

Tests uitvoeren (geen aparte pytest-installatie nodig):

```powershell
python -m unittest discover -s tests -p "test_*.py"
python -m pip check
```

## Installatie

Voer de opdrachten uit vanuit de hoofdmap van dit project. Onderstaand voorbeeld maakt een virtuele omgeving met Python 3.12 aan:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e .
```

`pyproject.toml` is de enige bron voor de Python-dependencies: PyTorch, torchvision, Ultralytics, TensorFlow, OpenCV, NumPy, Pillow en Matplotlib. De bewerkbare installatie installeert die dependencies en maakt het pakket `symbol_classifier` onder `src/` importeerbaar.

De `src`-indeling en package discovery staan ook in `pyproject.toml` (`[tool.setuptools.packages.find]`). Zo zijn imports zoals `from symbol_classifier.dataset import get_dataset` mogelijk na `python -m pip install -e .`. Een map als `src/myapp.egg-info/` is gegenereerde installatiemetadata, geen broncode; setuptools kan die bij een volgende installatie opnieuw aanmaken. De map hoort daarom niet in Git en wordt door `.gitignore` genegeerd.

## Label Studio starten

Vanuit deze projectmap start je Label Studio met:

```powershell
docker compose up -d
docker compose ps
```

Open daarna `http://localhost:8080`. `compose.yaml` gebruikt het bestaande externe
Docker-volume `mydata` voor de database, uploads en annotaties. Het volume moet al
bestaan; Compose maakt hiervoor geen lege vervangende opslag aan. De webinterface
is alleen via localhost bereikbaar. Stop de app met `docker compose down`;
het externe volume blijft behouden.

De imageversie staat vast op `heartexlabs/label-studio:1.20.0`, de lokaal aangetroffen
versie. Bij het herstellen is de bestaande lokale image met ID `9644cba2306b`
voorzien van die versietag. `docker compose logs --tail 50 label-studio` toont de
recente opstartlogs. Dit Docker-volume is bestaande annotatieopslag; geëxporteerde
datasets voor het trainingsproject blijven onder `ml_data/` staan.

## Bestanden en datasets

Alle datasets, bronafbeeldingen, annotaties en gegenereerde uitsneden staan onder `ml_data/`. Modelbestanden en trainingsruns behouden hun bestaande locatie. Voer scripts uit vanuit de projecthoofdmap.

| Pad | Inhoud |
| --- | --- |
| `ml_data/source_images/` | Oorspronkelijke afbeeldingen van wiskundige opgaven. |
| `ml_data/clipped_images/` | Handmatig uitgesneden afbeeldingen. |
| `ml_data/dataset_yolo/` | YOLO-detectiedataset met `images/train`, `images/val`, bijbehorende `labels/` en `dataset.yaml`. |
| `ml_data/dataset_versions/symbols_and_operators/` | Gedateerde symbooldatasets met bronbeelden, YOLO-annotaties en classifier-uitsneden. |
| `src/dataset/` | Script voor het maken van uitsneden uit annotaties en scripts voor datasetanalyse. |
| `legacy/` | Historische scripts; zie [uitleg en beperkingen](legacy/README.md). |
| `src/yolo/` | Training en inferentie met YOLO. |
| `src/symbol_classifier/` | CNN-architectuur, datalader, training, inferentie en evaluatie. |
| `runs/detect/` | Opgeslagen YOLO-trainingsruns, grafieken en gewichten. |
| `runs/legacy/` | Historische losse uitvoer zonder geregistreerde runmetadata. |
| `documentation/` | Technische deelbeschrijvingen, figuren en ontwikkelnotities. |

De annotaties zijn tekstbestanden in YOLO-formaat: per object een klasse-index gevolgd door genormaliseerde `x_center y_center breedte hoogte`. `ml_data/dataset_yolo/dataset.yaml` definieert de ene detectieklasse. Elke gedateerde symbooldataset heeft eigen `classes.txt` en `notes.json` met de classificatieklassen. `class_mapping.json` bevat de volgorde van de klassemappen die de classifier gebruikt.

## YOLO-detector

Het dashboard heeft onder **Onderdeel → YOLO** drie tabs: **Dataset**,
**Model trainen** en **Training runs**. Ook bij CNN en spatial relations is
**Dataset** de eerste tab.

Maak in de Dataset-tab een detectiedataset uit een bestaande gedateerde
symbooldataset of een YOLO-export ZIP met `images/`, `labels/` en `classes.txt`.
De maker gebruikt volledige bronafbeeldingen en bestaande annotaties; alle
symboolklassen worden detectieklasse `symbol`. Polygonen worden omgezet naar
omsluitende bounding boxes. De oorspronkelijke labels blijven bewaard.
De nieuwe versie staat onder `ml_data/dataset_versions/yolo/<datum-tijd>/`.
Je kiest validatiepercentage en seed. Complete bronafbeeldingen gaan naar één
split; identieke bestanden worden ontdubbeld. Er zijn minstens twee unieke
bronafbeeldingen nodig. Gerelateerde maar niet identieke foto's moet je zelf
gescheiden houden wanneer je generalisatie wilt meten.

Controleer de boxes in de preview en kies vervolgens bij **Model trainen** de
startgewichten (`yolo11n.pt` of een eerder `best.pt`), epochs, batchgrootte,
beeldgrootte, seed en apparaat. **Start YOLO-training** start een achtergrondproces
met een eigen map onder `runs/detect/yolo-<datum-tijd>/`. Er wordt pas getraind
na deze knop. De dataset wordt gecontroleerd en gehasht; de startgewichten
worden naar de run gekopieerd. Laat de dataset tijdens training ongewijzigd.
Early stopping gebruikt patience 20. Status, logs, metrics en checkpoints
(`weights/best.pt` en `weights/last.pt`) zijn beschikbaar via **Training runs**.
Er wordt niets automatisch naar de Raspberry Pi uitgerold.

### Dataset met variatie in camerahoek

Maak een aparte augmented detectiedataset met:

```powershell
python -m dataset.util.augment_yolo_dataset
```

Het script gebruikt OpenCV en NumPy voor perspectiefvariatie (beeldhoeken tot 5% verplaatsen), rotatie tot ±10°, schaalfactor 0,8–1,2 en verplaatsing tot ±10%. Er wordt niet gespiegeld en geen extra shear toegepast. YOLO-annotatiekaders worden met dezelfde matrix getransformeerd en tot het zichtbare beeld begrensd. Kaders kleiner dan 2 pixels of met minder dan 20% zichtbaar oppervlak worden weggelaten. Elke variant moet minimaal één object behouden.

De uitvoer staat onder `ml_data/dataset_yolo_augmented/`: 91 originele, geannoteerde trainingsbeelden plus vijf varianten per beeld (546 totaal), en de 23 originele validatiebeelden met ongewijzigde labels. Trainingsbeelden met lege labels worden uitgesloten en in de metadata vermeld. In de huidige bron betreft dat `6197cb39-s2_75.png`: dit beeld bevat symbolen maar heeft geen annotaties en mag daarom niet als achtergrondvoorbeeld worden gebruikt. Ontbrekende labelbestanden en ongeldige annotaties veroorzaken een fout vóór generatie. De brondataset wordt niet aangepast. Een bestaande uitvoermap wordt nooit overschreven. Opties zijn `--source`, `--output`, `--variants` en `--seed` (standaard 42); uitvoer moet onder `ml_data/` staan. `--source` verwacht een datasetmap met `dataset.yaml`, `images/train`, `images/val`, `labels/train` en `labels/val`.

`preview.jpg` toont voorbeelden met annotatiekaders. `metadata.json` bevat de instellingen, bronchecksums, gebruikte libraryversies en transformatiematrices. De gegenereerde map staat buiten Git. De nieuwe `dataset.yaml` bevat een absoluut pad: genereer deze opnieuw of pas `path` aan als je de dataset naar een andere computer verplaatst.

Na controle van de preview kun je zelf een training starten:

```powershell
yolo detect train model=yolo11n.pt data=ml_data/dataset_yolo_augmented/dataset.yaml epochs=100 imgsz=640 batch=16 name=symbol-detector-augmented degrees=0 translate=0 scale=0 shear=0 perspective=0 fliplr=0 flipud=0 mosaic=0 mixup=0 copy_paste=0
```

Deze opdracht schakelt aanvullende geometrische augmentatie en beeldcombinaties tijdens training uit, zodat de opgeslagen vervormingen niet worden gestapeld. Andere YOLO-augmentaties, zoals helderheid en kleurvariatie, kunnen nog actief zijn. Het generatiescript start geen training. Het verbetert de aparte CNN-classifier niet automatisch. De huidige validatiesplit blijft een interne vergelijking; gebruik daarnaast onafhankelijke camerafoto's vanuit verschillende hoeken om praktische verbetering te meten.

De bestaande run `runs/detect/symbol-detector4/` is getraind met `yolo11n.pt`, 100 epochs, afbeeldingen van 640 pixels en batchgrootte 16. Het beste gewicht staat in `runs/detect/symbol-detector4/weights/best.pt`; metrics en grafieken staan in dezelfde runmap.

Een nieuwe training kan vanuit de projecthoofdmap met de Ultralytics-CLI worden gestart:

```powershell
yolo detect train model=yolo11n.pt data=ml_data/dataset_yolo/dataset.yaml epochs=100 imgsz=640 batch=16 name=symbol-detector
```

Voor detectie en classificatie samen gebruik je de dashboardtab **End-to-end**
of de scannerclient. De oorspronkelijke losse YOLO-demos staan onder
`legacy/yolo/` als ontwikkelhistorie.

## Eigen CNN-classifier

### Rechte papierlijnen verwijderen

De herhaalbare rasterlijnvergelijking staat in
`symbol_classifier.experiments.gridline_comparison`. Zij maakt een eigen
onbewerkte datasetkopie en vier gefilterde versies onder
`ml_data/dataset_versions/symbols_and_operators/`. Alle crops houden hun klasse,
bestandsnaam en train/validatiesplit. De dashboardnamen beginnen met
**Rasterlijnproef**. Bronpagina's blijven onbewerkt; de filters werken op crops.

```powershell
python -m symbol_classifier.experiments.gridline_comparison --dataset-version <gedateerde-bronversie>
```

Dit traint `cnn_v1_extra_pool` voor onbewerkt, Hough + Telea, morfologie + Telea,
morfologie + Navier-Stokes en morfologie + inktbescherming, met seeds 42 en 123,
batchgrootte 32, learning rate 0.001 en maximaal 25 epochs met early stopping.
De tien runs staan afzonderlijk onder `runs/models/cnn_v1_extra_pool/` en
verschijnen na voltooiing in het dashboard. Iedere run bevat ook
`original_input_metrics.json`: evaluatie op de onbewerkte validatiebeelden.
Het vergelijkingsrapport staat onder `runs/architecture_comparisons/<tijdstip>-gridline/`.
Vergelijk de gefilterde modellen zowel op hun eigen invoertype als op dezelfde
onbewerkte validatieset; gebruik bij toepassing van een gefilterd model ook de
bijbehorende preprocessing.

Met `--prepare-only` maak je eerst alleen de datasets. Daarna start
`--experiment <pad-naar-vergelijkingsmap>` de trainingsreeks. Een mislukte of via
het dashboard gestopte training stopt de wachtrij; eerdere resultaten blijven
behouden. Datasets en bestaande modellen worden niet overschreven.
Dit is een nieuwe vergelijking op de gekozen bronversie, geen claim dat de
verdwenen historische datasets exact zijn gereconstrueerd.

In de dashboardtab **Dataset** open je **Dataset transformeren — papierlijnen verwijderen**. Kies een bestaande dataset of upload een Label Studio YOLO-with-images-ZIP. Stel het filter in en controleer voor een bestaande dataset een crop via **Toon filtervoorbeeld** (origineel, bewerkt beeld en masker). **Maak getransformeerde dataset** verwerkt daarna elke PNG-crop in zowel `classifier/train/` als `classifier/val/`, met voortgangsweergave. Het resultaat verschijnt als een nieuwe gedateerde dataset en wordt direct geselecteerd voor bekijken, evalueren en trainen. Een bestaande split wordt exact behouden; bij ZIP-import worden de crops en de split eerst eenmalig gemaakt. De originele dataset blijft intact. Bronpagina's en YOLO-labels worden ongewijzigd meegekopieerd als herkomst; het lijnfilter geldt voor de classifier-crops. Metadata registreert de ouderversie, instellingen en aantallen. Bij fouten wordt geen gedeeltelijke dataset gepubliceerd. Gebruik dezelfde preprocessing bij latere inference als je een model op zulke bewerkte crops traint.

`dataset.util.remove_paper_lines` zoekt lange, vrijwel horizontale of verticale papierlijnen met Canny/Hough, controleert het contrast langs de lijn en vult het masker met OpenCV-inpainting. Donkere penstrepen worden zoveel mogelijk beschermd. De beeldafmetingen blijven gelijk; het script weigert bestaande bestanden te overschrijven.

```powershell
python -m dataset.util.remove_paper_lines ml_data/processed/zero_original_example.png --output ml_data/processed/voorbeeld_zonder_lijnen.png --mask-output ml_data/processed/voorbeeld_lijnmasker.png
```

Wit in het masker geeft aan welke pixels worden aangepast. `--min-length` bepaalt welk deel van de beeldbreedte/-hoogte een lijn moet beslaan (standaard 0,65); `--max-angle` is de toegestane afwijking van horizontaal/verticaal (10 graden). `--line-width` is de verwijderband in pixels (7); pas deze aan de resolutie aan. `--ink-contrast` beschermt pixels die zoveel donkerder zijn dan hun lokale achtergrond (100; lager beschermt meer). Rechte tekens zoals `-`, `/`, `=` en `1` kunnen op papierlijnen lijken, vooral in kleine crops. Inspecteer daarom het resultaat en masker. Voor verwerking van een hele dataset is detectie op de volledige bronpagina doorgaans veiliger dan op losse tekens. Dit filter wordt niet automatisch toegepast bij training of inference; bestaande datasets en modellen blijven ongewijzigd.

`src/dataset/util/prepare_classifier_dataset.py` maakt uitsneden uit `images/` en `labels/` van een gedateerde dataset. Daarna verdeelt het de uitsneden per klasse met een vaste seed in 80% training en 20% validatie, onder `classifier/train/class_<index>/` en `classifier/val/class_<index>/`. De originele YOLO-bestanden blijven intact. De versiemappen staan niet in Git. Het script weigert bestaande uitvoer te overschrijven. Nieuwe exports krijgen automatisch crops via de importfunctie; voor aparte uitvoer kun je `--dataset-version` en `--output` gebruiken.

```powershell
python -m dataset.util.prepare_classifier_dataset --help
```

De Label Studio-export `project-1-at-2026-11-19-17-01-edcfcc96.zip` bevat drie bronafbeeldingen en 1.040 annotaties, met dezelfde volgorde van de 15 klassen als voorheen. Deze levert 832 trainingsuitsneden en 208 validatie-uitsneden op. De vorige dataset, inclusief de oude 808/202-split, is lokaal bewaard onder `ml_data/backups/symbols_and_operators_before_20261119_1701/` (niet in Git). Eerder gerapporteerde scores op 202 validatiebeelden horen bij die oude split en zijn niet rechtstreeks vergelijkbaar met de nieuwe split. Alle 15 klassen hebben voorbeelden in beide sets. Uitsneden uit dezelfde bronafbeelding kunnen wel in beide sets terechtkomen; validatiescores meten daardoor niet betrouwbaar hoe het model op volledig nieuwe bronafbeeldingen presteert.

De gedateerde datasets staan onder `ml_data/dataset_versions/symbols_and_operators/` (niet in Git):

| Versie | Bronfoto's | Annotaties | Train | Validatie |
| --- | ---: | ---: | ---: | ---: |
| `20251201-2023/` | 2 | 1.010 | 808 | 202 |
| `20261119-1701/` | 3 | 1.040 | 832 | 208 |
| `20261119-1949/` | 3 | 1.139 | 911 | 228 |

Het dashboard biedt uitsluitend complete gedateerde datasets aan, van nieuw naar oud. De nieuwste versie is standaard geselecteerd. **Dataset voor evaluatie**, **Dataset bekijken** en **Dataset voor training** zijn onafhankelijke keuzes; een modelrun bepaalt de dataset niet. Evaluatie, fouten, resizevergelijking, inference-voorbeeldmappen, en end-to-end volgen de gekozen evaluatiedataset. Labels worden afgeleid van de mapnaam (`YYYYMMDD-HHMM`), zonder een lijst met versienamen in de code. De trainingskeuze levert zowel de trainings- als validatiebeelden voor die run. `metadata.json` en `status.json` registreren de versie, het absolute datasetpad en een SHA-256-vingerafdruk van de klassen en crops; metadata bevat ook de aantallen per klasse en split.

Voor de oudste dataset is de oorspronkelijke exportdatum onbekend. `20251201-2023` verwijst naar de eerste Git-registratie (commit `e20b7c5`), zoals vastgelegd in `dataset_version.json`. Oude versienamen in bestaande runrecords worden via de metadata naar het datumlabel vertaald; de runrecords zelf blijven behouden.

In **Dataset → Dataset toevoegen** kun je een **YOLO with Images**-ZIP via de bestandskiezer uploaden. Via **Lokale map of ZIP** kun je ook het pad naar een ZIP of een uitgepakte exportmap met `images/`, `labels/` en `classes.txt` plakken. Klik **Importeer dataset**: de bestanden worden automatisch naar een nieuwe gedateerde projectmap gekopieerd en de crops worden gemaakt. De nieuwe versie wordt daarna direct geselecteerd voor bekijken, evalueren en trainen. Dit werkt ook als er nog geen datasets zijn. Importeren van dezelfde inhoud maakt altijd een nieuwe versie.

De importer ondersteunt zowel klassieke YOLO-boxregels (`klasse x_center y_center breedte hoogte`) als YOLO-polygonen/vierhoeken (`klasse x1 y1 x2 y2 ...`; onder andere 9 velden voor 4 hoekpunten). Voor polygonen wordt de omsluitende, asgerichte bounding box gebruikt om crops te maken; `labels/` wordt daarmee genormaliseerd naar het vijfveldenformaat voor de bestaande detectie- en evaluatiecode. De originele annotatiebestanden blijven byte-identiek onder `original_labels/` bewaard en worden ook bij datasettransformaties meegenomen. `dataset_version.json` registreert het bronformaat en de conversie. Ongeldige annotaties geven nu een melding met bestandsnaam en regelnummer.

Via de commandoregel kan dezelfde import met:

```powershell
python -m dataset.util.import_symbol_dataset "C:\pad\naar\project-1-at-YYYY-MM-DD-HH-MM-export.zip"
```

Elke import maakt onder `ml_data/dataset_versions/symbols_and_operators/` een eigen map `YYYYMMDD-HHMMSS-microseconden`, gebaseerd op het lokale importtijdstip. Er is geen SHA-controle die een import tegenhoudt of verbergt. De exportdatum uit de ZIP-bestandsnaam blijft apart bewaard in `dataset_version.json`, samen met het bronbestand, importtijdstip en splitinstellingen. Bij een andere bestandsnaam kan de exportdatum expliciet met `--exported-at YYYY-MM-DDTHH:MM` worden opgegeven, maar dit is niet verplicht. Bestaande versies worden niet overschreven. Het dashboard ontdekt de versie bij verversen en sorteert op importtijdstip, met de datum uit oudere mappen als terugval. De splits worden per import opnieuw gemaakt en zijn dus geen vaste, onafhankelijke vergelijkingsset voor modellen die op andere versies zijn getraind.

Imports en transformaties bouwen hun uitvoer in een verborgen zustermap die de toegangsrechten van de datasetroot erft. Pas na succesvolle validatie wordt die map atomair gepubliceerd. Een private `TemporaryDirectory` mag niet rechtstreeks als dataset worden verplaatst: op Windows kunnen de beperkte tijdelijke-maprechten dan het dashboardaccount buitensluiten, waardoor een complete dataset niet in de lijst verschijnt.

In **Dataset** kun je de geselecteerde versie verwijderen via **Dataset verwijderen**. Na het aanvinken van de bevestiging verwijdert **Verwijder deze dataset** uitsluitend die versiemap met bronbeelden, annotaties en crops. Getrainde modellen blijven behouden. Het dashboard weigert verwijdering buiten de versiemap en blokkeert verwijderen wanneer een training de dataset nog gebruikt.

Onder **Dataset bekijken** kun je een **Datasetnaam** invoeren en opslaan. Die naam wordt als `display_name` in de versiemetadata bewaard en verschijnt naast de datum in alle datasetkeuzelijsten. De gedateerde mapnaam, dataset-ID, sortering en bestaande modelverwijzingen blijven gelijk. Een lege naam herstelt alleen het datumlabel. Een nieuwe getransformeerde dataset neemt deze vrije naam niet automatisch over.

Onder **Alle datasets verwijderen** kun je alle gedateerde versiemappen tegelijk verwijderen na een aparte bevestiging. Alle doelmappen en lopende trainingen worden gecontroleerd voordat de eerste map wordt verwijderd. Modelruns, andere ML-datasets en importmappen blijven behouden. Daarna toont het dashboard het importformulier om opnieuw een dataset toe te voegen.

Elke versie bevat de bronafbeeldingen, YOLO-labels, klasseninformatie en `classifier/train`- en `classifier/val`-uitsneden. Bij het hernoemen van de oude snapshots zijn de splits exact behouden. De losse ongedateerde map is verwijderd nadat alle 1.048 bestanden byte-voor-byte in `20261119-1701` waren teruggevonden. Alle classifier-, analyse- en crop-tools gebruiken nu gedateerde versies. Losse CLI-tools kiezen standaard de nieuwste import; met `--dataset-version` kun je een specifieke versie kiezen. Expliciete datasetpaden voor experimenten blijven ondersteund. Let op: 154 beelden uit de validatieset van `20261119-1701` zaten in de trainingsset van `20251201-2023`; gebruik die score van een op de oudste versie getraind model niet als onafhankelijke validatiescore.

Het CNN gebruikt RGB-afbeeldingen van 128 × 128 pixels, batchgrootte 32 en maximaal 25 epochs. Het berekent klassegewichten en gebruikt early stopping, een checkpoint en een lagere leersnelheid bij stagnerende validatie. De scripts schakelen CUDA voor dit model uit.

Wanneer de datamap aanwezig is, start de training met:

```powershell
python -m symbol_classifier.model_training --model cnn_v1 --epochs 25 --seed 42
```

Dit schrijft een afzonderlijke run onder `runs/models/cnn_v1/` en bepaalt het
aantal klassen uit de gekozen dataset. Geef `--dataset-version` mee om de
dataset expliciet vast te zetten. De baseline wordt niet overschreven.

Gebruik het dashboard voor inferentie en evaluatie van een geselecteerde
modelrun. Eerdere losse scripts staan in `legacy/` en zijn geen actuele
startpunten.

### Visueel prestatiedashboard

Op Windows kun je de lokale `.venv` gebruiken via het beheerscript in de projectroot:

```powershell
.\dashboard.ps1 start
.\dashboard.ps1 status
.\dashboard.ps1 stop
.\dashboard.ps1 restart
.\dashboard.ps1 logs
```

Het dashboard staat op `http://localhost:8501`. Gebruik eventueel
`powershell -ExecutionPolicy Bypass -File .\dashboard.ps1 start` als de lokale
execution policy scripts blokkeert. Vanuit Git Bash werken dezelfde acties met
`bash dashboard.sh start` (of `stop`, `restart`, `status`, `logs`).

De dashboardcode onder `src/symbol_classifier/` is per verantwoordelijkheid verdeeld:

| Bestand | Verantwoordelijkheid |
| --- | --- |
| `dashboard.py` | Startpunt, gedeelde dataset/modelkeuze en indeling van de tabs. |
| `dashboard_config.py` | Paden, beeldgrootte en resize-opties. |
| `dashboard_runtime.py` | Runs vinden, training starten/stoppen en modelruns verwijderen. |
| `dashboard_analysis.py` | Gecachte evaluatie, beeldvergelijkingen en grafieken. |
| `dashboard_results.py` | Scores, confusion matrices, fouten, inference en end-to-endweergave. |
| `dashboard_dataset.py` | Datasetbeheer, mutaties en resizevergelijking. |
| `dashboard_training.py` | Trainingsformulier, runbeheer en learning curves. |

De views krijgen de geselecteerde model- en datasetgegevens expliciet mee.
Datasetbladeren staat los van de evaluatiekeuze; resizevergelijking volgt de
evaluatiekeuze zodat foutvoorbeelden bij het geselecteerde model blijven horen.
De YOLO- en spatial-dashboards hebben ieder eigen renderfuncties per tab in hun
`dashboard.py`. Widgetkeys blijven stabiel tussen Streamlit-reruns.

Het Streamlit-dashboard toont accuracy, balanced accuracy, macro-F1, precision en
recall per klasse, confusion matrices, fouten en inference. De modelselector
bestuurt resultaten en inference samen. De Dataset-tab toont klassebalans en
laat twee uitsneden vergelijken na resize.

De modelstandaard gebruikt TensorFlow-bilinearresize naar `128×128`, met RGB
float32-pixels in `[0,255]`, zonder antialiasing of behoud van verhouding.
Pillow-methodes en de preview met behoud van verhouding zijn diagnostische
alternatieven. Alleen de beeldweergave wordt naar 8 bit afgerond; modelinvoer
behoudt de fractionele pixels. Dashboard-inference, end-to-endclassificatie en
CNN-hoekexperimenten delen `input_preprocessing.classifier_input`.

**Voorspel A en B na resize** toont de top drie modelscores. De tab **Training
runs** toont de verhouding tussen de hoeveelheid trainingsdata en gemiddelde
validatieprestaties over seeds. In de inference-tab kun je een bestand uploaden
of uit projectmappen kiezen:

```powershell
python -m streamlit run src/symbol_classifier/dashboard.py
```

De tab **End-to-end** voert een geselecteerde detectorrun en de bovenaan geselecteerde
classifier achter elkaar uit op een volledig geannoteerde validatiepagina. Detecties
worden met een instelbare IoU-drempel één-op-één aan de YOLO-annotaties gekoppeld. De
tab rapporteert detectorprecision en -recall, classificatie-accuracy op gematchte
crops en end-to-end precision, recall en F1. De visualisatie onderscheidt volledig
correcte symbolen, verkeerde classificaties, gemiste annotaties en extra detecties.
De huidige end-to-end-validatieset bevat maar één bronpagina en is daarom nog geen
onafhankelijke test van generalisatie.

In **Resize vergelijking** hebben A en B elk een eigen checkbox **Alleen fout voorspelde beelden**. Iedere checkbox filtert alleen die kolom op fouten van het geselecteerde model in het gekozen datasetdeel (training of validatie). Klassen zonder fouten verdwijnen alleen uit de gefilterde kolom. Uitgevinkt kun je alle beelden kiezen, inclusief goed voorspelde voorbeelden. Ieder beeld toont `werkelijk → voorspeld`, zodat je een fout met een goed voorbeeld kunt vergelijken. De foutselectie gebruikt de standaard modelresize; alternatieve interpolatie verandert de selectie niet.

In de tab **Model trainen** kies je `build_cnn()` (CNN v1) of `build_cnn_v2()` (CNN v2), het maximale aantal epochs, de seed, de batchgrootte en de learning rate. De standaard learning rate is `0.001`. De gekozen waarde initialiseert de Adam-optimizer en wordt in de metadata en status van de run opgeslagen. De training draait als een apart lokaal Python-proces, zodat het dashboard bruikbaar blijft. Met **Status vernieuwen** zie je de actuele epoch, validatie-accuracy en trainingslog. Een actieve dashboardtraining kan na bevestiging met **Stop training** direct worden beëindigd. Reeds geschreven checkpoints, historie en logs blijven dan in de runmap staan en de status wordt `stopped`. Na een normaal voltooide training verschijnt de run in de modelselector bovenaan.

Onder in dezelfde tab kun je met een multiselect één of meerdere voltooide dashboardruns tegelijk verwijderen. Dit verwijdert de volledige gekozen runmappen met de gecompileerde modellen, metrics, historie en TensorBoard-data. De functies `build_cnn()` en `build_cnn_v2()` blijven in de broncode staan. De bestaande baseline `symbol_classifier_final.keras` is niet verwijderbaar vanuit het dashboard.

Iedere dashboardtraining krijgt een eigen map onder `runs/models/<architectuur>/<tijdstip>/` met:

- `best.keras`: het checkpoint met de beste validatie-accuracy;
- `final.keras`: het model met de door early stopping herstelde beste gewichten;
- `metadata.json`: architectuur, seed, parameters en datasetinformatie;
- `metrics.json`: algemene metrics, confusion matrix en metrics per klasse;
- `history.csv`: metrics per epoch;
- `status.json`: de actuele of afgeronde trainingsstatus;
- `tensorboard/`: TensorBoard-events.

Dezelfde trainer kan ook buiten Streamlit worden gestart:

```powershell
python -m symbol_classifier.model_training --model cnn_v2 --epochs 25 --seed 42 --learning-rate 0.001
```

De dashboardtraining overschrijft `symbol_classifier_final.keras` niet. De bestaande baseline en iedere nieuwe run blijven afzonderlijk selecteerbaar.

De huidige trainer schrijft `history.csv` en TensorBoard-logs in de eigen
runmap onder `runs/models/`. Voor de curves per epoch en het overzicht van
runs gebruik je TensorBoard:

```powershell
python -m tensorboard.main --logdir runs
```

### Gevoeligheid voor rotatie en perspectief

Rotatie- en perspectiefexperimenten zijn beschikbaar via de CLI
`symbol_classifier.experiments.robustness`. De eerdere dashboardmodule is niet
meer aangesloten en is bij het opruimen verwijderd. Kies expliciet een model
en dataset; de CLI gebruikt geen dashboardselectie. Er wordt niets getraind
en er worden geen modellen of datasetbestanden overschreven.

Elke proef verandert één factor: rotatie (±5, 10, 20, 30 graden),
perspectief links/rechts of boven/onder (±0,1 en 0,2), schaal (0,8 en 1,2),
verplaatsing (±10%) of shear (±5 en 10 graden). Er wordt niet gespiegeld.
Perspectiefwaarden zijn fracties van de beeldafmetingen, geen fysieke camerahoeken.
Het canvas wordt zo nodig uitgebreid met lichtgrijs om afsnijden te vermijden.
Dat kan ook de effectieve schaal na modelresize veranderen.

CNN-resultaten bevatten accuracy, balanced accuracy, macro-F1, metrics per klasse,
confusion matrices en aantallen veranderde, verloren en gewonnen correcte voorspellingen.
Ook `6 → 0` en `4 → 0` worden afzonderlijk geteld. De CNN-invoer blijft RGB float32,
bilineair geschaald naar 128×128 zonder extra normalisatie. YOLO-resultaten bevatten
precision, recall, F1 en gemiddelde IoU van gematchte boxes bij de gekozen drempels.
Dit is geen mAP- of maskerevaluatie.

Rapporten worden opgeslagen onder `runs/robustness/<tijdstip-id>/`, met
modelidentiteit, modelchecksum, bronchecksums, instellingen en voorspellingen.
De CLI start je bijvoorbeeld zo (pas de paden aan de aanwezige modellen aan):

```powershell
python -m symbol_classifier.experiments.robustness --mode classifier --model runs/models/cnn_v1/20261102-155747-759022/final.keras
python -m symbol_classifier.experiments.robustness --mode detector --model runs/detect/symbol-detector-augmented-20261118-01/weights/best.pt
```

Standaard test de CLI rotatie en beide perspectiefrichtingen. Met `--kinds` kies je
bijvoorbeeld `rotation shear scale`; `--dataset` kiest een andere validatiemap met
dezelfde indeling. Dit meet gevoeligheid op bestaande bronnen. Of trainen met
augmentation helpt, vereist een aparte training en vergelijking op een vaste
testset met onafhankelijke camerafoto's.

### Learning-curve-experiment

Het learning-curve-experiment traint steeds een nieuw model op 25%, 50%, 75% en 100% van de trainingsset. Het gebruikt standaard drie seeds en houdt de volledige validatieset voor iedere run gelijk. De selectie gebeurt per klasse en is binnen iedere seed genest: de kleinere subset maakt steeds deel uit van de grotere subset. Daardoor meet het experiment vooral het effect van de totale hoeveelheid trainingsdata terwijl de klasseverhouding ongeveer gelijk blijft.

Controleer eerst de aantallen zonder modellen te trainen:

```powershell
python -m symbol_classifier.experiments.learning_curve --dry-run
```

Start daarna het volledige experiment met twaalf trainingen:

```powershell
python -m symbol_classifier.experiments.learning_curve
```

De resultaten komen in `runs/learning_curve/<tijdstip>/`. `results.csv` bevat de algemene metrics, `per_class.csv` bevat precision, recall en F1 per klasse en iedere submap bevat de trainingshistorie en TensorBoard-logs. Individuele modellen worden standaard niet bewaard. Voeg `--save-models` toe als die ook nodig zijn. Een onderbroken experiment kan met `--output-dir runs/learning_curve/<tijdstip>` worden hervat; reeds voltooide combinaties worden dan overgeslagen.

De tab **Training runs** van het dashboard leest automatisch het nieuwste resultaatbestand. Hij groepeert de seeds per hoeveelheid trainingsdata en toont het gemiddelde met één standaardafwijking. De huidige train- en validatie-uitsneden komen wel uit dezelfde twee bronafbeeldingen. Het experiment meet daardoor interne verbetering op deze afbeeldingen en nog geen generalisatie naar nieuw handschrift of nieuwe foto’s.

De klasseverdeling van de nieuwste geïmporteerde dataset kun je vanuit de projecthoofdmap zo bekijken (of kies een datum met `--dataset-version`):

```powershell
python -m dataset.analysis.class_distribution
```

### Mogelijke verbeteringen aan de classifier

De volgende punten zijn geschikte experimenten om de prestaties en generalisatie van het huidige model te verbeteren:

1. **Behoud de beeldverhouding van uitsneden.** De datalader schaalt iedere uitsnede direct naar 128 × 128 pixels. Daardoor worden smalle symbolen zoals `1` en brede symbolen zoals `=` vervormd. Vul de uitsnede eerst aan tot een vierkant met de achtergrondkleur en verklein hem daarna.
2. **Voeg meer onafhankelijke bronafbeeldingen toe.** De historische dataset van 1.010 uitsneden kwam uit slechts twee bronafbeeldingen. Het actuele aantal hangt af van de gekozen datasetversie. Nieuwe afbeeldingen voegen variatie toe in handschrift, pennen, belichting en papier en maken een validatieset per bronafbeelding mogelijk.
3. **Experimenteer met `GlobalAveragePooling2D`.** De huidige `Flatten()` zet de laatste feature maps om in veel invoerwaarden voor de dense laag, waardoor een groot deel van de modelgewichten daar zit en het risico op overfitting toeneemt. Vergelijk deze architectuur met een variant die `GlobalAveragePooling2D()` gebruikt.
4. **Voeg lichte helderheids- en contrastvariatie toe.** Kleine variaties maken het model minder gevoelig voor scans en wisselende belichting. Houd de grenzen klein, zodat de inkt zichtbaar en het label geldig blijft.
5. **Bied klassen evenwichtiger aan tijdens training.** Klassegewichten corrigeren de loss, maar vaak voorkomende klassen worden nog steeds vaker aan het model getoond. Vergelijk de huidige aanpak met balanced sampling of extra augmentatie voor minder voorkomende klassen.

Een logisch eerste experiment combineert ongeveer 10% extra ruimte rond ieder begrenzingskader, behoud van de beeldverhouding en een willekeurige rotatie van maximaal 5 graden. Pas augmentatie alleen op de trainingsset toe. Gebruik geen horizontale of verticale spiegeling en vermijd grote rotaties, omdat daarmee de betekenis van symbolen kan veranderen. Houd de bestaande validatieset ongewijzigd tijdens een vergelijking, zodat het effect van iedere aanpassing meetbaar blijft.

`dataset.analysis.duplicate_detection` en `dataset.analysis.image_sizes_aspect_ratios`
gebruiken gedateerde datasets; kies de versie met `--dataset-version` en de split
met `--split train` of `--split val`.

## Logboek

### 2026-11-19 – Gevoeligheid voor rotatie en perspectief meten

Een gepaard hoekexperiment is toegevoegd aan het dashboard en als CLI. De eerste
CNN-proef gebruikt `cnn_v1`, run `20261102-155747-759022`, op 202 validatiebeelden.
Accuracy is 91,1% op de originelen, 82,2% bij -10° en 85,1% bij +10°. Bij ±20°
daalt accuracy tot 65,8–68,3%. Dit betreft dit specifieke runmodel, niet de historische
baseline `symbol_classifier_final.keras`. De volledige proef bewaart ook macro-F1,
balanced accuracy, klassemetrics en veranderde voorspellingen. Deze gevoeligheid
maakt rotatieaugmentation een zinvol vervolgexperiment, maar bewijst nog niet dat
training ermee de praktijkresultaten verbetert. Er is geen nieuwe training gestart.

### 2026-11-16 – Symboolherkenning in de praktijk

De praktische toepassing van de symboolherkenning is momenteel slecht. Het model is getraind op afbeeldingen onder optimale omstandigheden en kan daardoor onvoldoende omgaan met symbolen die vanuit andere hoeken zijn gefotografeerd. Er wordt nu gewerkt aan het verbeteren van de herkenning bij afwijkende opnamehoeken.

### 2026-09-23 – Confusionanalyse CNN v1 en toevoeging CNN v2

De per-klasse-resultaten van het dashboard horen bij het lokaal opgeslagen `symbol_classifier_final.keras`. Dit model gebruikt CNN v1 uit `build_cnn()`. Op de huidige validatieset bevat klasse `0` 23 afbeeldingen. Het model classificeert daarvan 21 correct en twee als `8`, wat een recall van ongeveer 91,3% geeft.

Het belangrijkste probleem is de precision van klasse `0`. Het model voorspelt 31 afbeeldingen als `0`, waarvan er 21 werkelijk een nul zijn. De overige tien voorspellingen zijn false positives: drie zessen, drie vieren, één acht, één twee, één vijf en één deelteken worden als `0` geclassificeerd. Daardoor heeft `0` bij dit model ongeveer 67,7% precision en 77,8% F1. Het model kan nullen dus meestal vinden, maar gebruikt de klasse `0` te vaak voor visueel vergelijkbare ronde symbolen. Vooral de verwarring `6 → 0` en `4 → 0` is een concreet verbeterpunt.

De drie 100%-runs van het learning-curve-experiment kwamen voor `0` gemiddeld uit op ongeveer 79% precision, 90% recall en 84% F1. Die modellen zijn niet opgeslagen en hebben `symbol_classifier_final.keras` niet vervangen. De laagste gemiddelde F1-scores in dat experiment waren ongeveer 75% voor `*` en 78% voor `-`. Deze waarden zijn onzeker omdat de validatieset slechts vijf sterren en tien mintekens bevat.

Als architectuurexperiment is `build_cnn_v2()` toegevoegd. CNN v1 heeft 4.289.615 parameters, waarvan ongeveer 4,2 miljoen in de verbinding tussen `Flatten()` en `Dense(128)` zitten. CNN v2 gebruikt vier convolutionele blokken met batch normalization, gevolgd door `GlobalAveragePooling2D`, `Dense(128)` en dropout van 0,3. Deze variant heeft 424.687 parameters. De hypothese is dat hij minder makkelijk voorbeelden memoriseert en robuustere vormkenmerken leert voor onder andere `0`, `4`, `6`, `8` en `9`. CNN v2 is nog niet getraind of geëvalueerd; bovenstaande confusion-resultaten mogen daarom niet aan deze variant worden toegeschreven.

Alle genoemde validatieresultaten blijven een interne meting: de trainings- en validatie-uitsneden komen uit dezelfde twee bronafbeeldingen. Een toekomstige vergelijking tussen CNN v1 en CNN v2 moet dezelfde dataset, validatieset en meerdere seeds gebruiken.

### 2026-09-23 – Eerste volledige CNN-v2-run mislukt

CNN v2 is vanuit het dashboard getraind in run `20260923-113833-103317` met seed 42, batchgrootte 32 en maximaal 25 epochs. Early stopping beëindigde de training na zes epochs en herstelde epoch 1 als beste checkpoint. De trainingsaccuracy steeg ondertussen van 18,7% naar 56,9%, maar de validatie-accuracy bleef iedere epoch op 2,48%. De validatieloss liep op van 2,87 naar 9,49.

Het herstelde model voorspelt alle 202 validatiebeelden als `class_0`, oftewel `*`. Daardoor zijn balanced accuracy 6,7%, macro-precision 0,17% en macro-F1 0,32%. Deze v2-run is dus niet bruikbaar als classifier.

Het grote verschil tussen de stijgende trainingsaccuracy en volledig ingestorte validatie wijst op verschillend gedrag tussen training en evaluatie. De batch-normalizationlagen zijn de eerste verdachte: tijdens training gebruiken ze batchstatistieken en tijdens validatie voortschrijdende statistieken. De kleine dataset en vroege stopping kunnen die statistieken onbetrouwbaar maken. `GlobalAveragePooling2D` kan daarnaast te veel ruimtelijke informatie verwijderen, maar verklaart minder direct waarom exact één klasse voor ieder beeld wordt gekozen. Verander CNN v2 niet stilzwijgend; maak voor een vervolgexperiment een nieuwe modelvariant en wijzig eerst slechts één factor, bijvoorbeeld dezelfde architectuur zonder batch normalization.
