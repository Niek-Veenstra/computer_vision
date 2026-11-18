# Machine learning voor wiskundesymbolen

Dit project bevat twee modellen voor beelden met wiskundige symbolen:

1. Een **YOLO11n-detector** vindt symbolen in een afbeelding. De detectiedataset heeft één klasse: `symbol`.
2. Een **eigen CNN-classificatiemodel** herkent een uitgesneden symbool als een van 15 klassen: `*`, `+`, `-`, `/`, `0` tot en met `9` en `=`.

De modellen hebben aparte datasets en scripts. De detector levert begrenzingskaders; de classifier werkt op losse uitsneden. Er is momenteel geen script dat beide modellen automatisch achter elkaar uitvoert.

## Installatie

Voer de opdrachten uit vanuit de hoofdmap van dit project. Onderstaand voorbeeld maakt een virtuele omgeving met Python 3.12 aan:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e .
```

`pyproject.toml` is de enige bron voor de Python-dependencies: PyTorch, torchvision, Ultralytics, TensorFlow, OpenCV, NumPy, Pillow en Matplotlib. De bewerkbare installatie installeert die dependencies en maakt het pakket `symbol_classifier` onder `src/` importeerbaar.

De `src`-indeling en package discovery staan ook in `pyproject.toml` (`[tool.setuptools.packages.find]`). Zo zijn imports zoals `from symbol_classifier.dataset import get_dataset` mogelijk na `python -m pip install -e .`. Een map als `src/myapp.egg-info/` is gegenereerde installatiemetadata, geen broncode; setuptools kan die bij een volgende installatie opnieuw aanmaken. De map hoort daarom niet in Git en wordt door `.gitignore` genegeerd.

## Bestanden en datasets

Alle datasets, bronafbeeldingen, annotaties en gegenereerde uitsneden staan onder `ml_data/`. Modelbestanden en trainingsruns behouden hun bestaande locatie. Voer scripts uit vanuit de projecthoofdmap.

| Pad | Inhoud |
| --- | --- |
| `ml_data/source_images/` | Oorspronkelijke afbeeldingen van wiskundige opgaven. |
| `ml_data/clipped_images/` | Handmatig uitgesneden afbeeldingen. |
| `ml_data/dataset_yolo/` | YOLO-detectiedataset met `images/train`, `images/val`, bijbehorende `labels/` en `dataset.yaml`. |
| `ml_data/symbols_and_operators/` | Afbeeldingen en YOLO-annotaties voor de 15 afzonderlijke symboolklassen. |
| `src/dataset/` | Script voor het maken van uitsneden uit annotaties en scripts voor datasetanalyse. |
| `src/training/` | Scripts voor handmatig uitsnijden en een willekeurige 80/20 train/validatieverdeling. |
| `src/yolo/` | Training en inferentie met YOLO. |
| `src/symbol_classifier/` | CNN-architectuur, datalader, training, inferentie en evaluatie. |
| `runs/detect/` | Opgeslagen YOLO-trainingsruns, grafieken en gewichten. |

De annotaties zijn tekstbestanden in YOLO-formaat: per object een klasse-index gevolgd door genormaliseerde `x_center y_center breedte hoogte`. `ml_data/dataset_yolo/dataset.yaml` definieert de ene detectieklasse. `ml_data/symbols_and_operators/classes.txt` en `ml_data/symbols_and_operators/notes.json` definiëren de 15 classificatieklassen. `class_mapping.json` bevat de volgorde van de klassemappen die de classifier gebruikt.

## YOLO-detector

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

Een bestaande inferentiedemo staat in `src/yolo/yolo_inference.py`. Die leest één voorbeeldafbeelding, toont de detecties in een OpenCV-venster en schrijft `output.jpg`:

```powershell
python src/yolo/yolo_inference.py
```

Hiervoor is een grafische omgeving nodig. De afbeelding en het modelpad zijn in het script vastgelegd. Het trainingsscript `src/yolo/yolo_train.py` gebruikt `ml_data/dataset_yolo/dataset.yaml`. Het initialiseert YOLO nog zonder expliciet modelbestand; stel het gewenste model in voordat je dat script gebruikt.

## Eigen CNN-classifier

`src/dataset/util/prepare_classifier_dataset.py` maakt eerst uitsneden uit beide afbeeldingen en hun annotaties in `ml_data/symbols_and_operators/images/` en `ml_data/symbols_and_operators/labels/`. Daarna verdeelt het de uitsneden per klasse met een vaste seed in 80% training en 20% validatie. De uitvoer staat in `ml_data/symbols_and_operators/classifier/train/class_<index>/` en `ml_data/symbols_and_operators/classifier/val/class_<index>/`. De originele YOLO-bestanden blijven intact. De gegenereerde map staat niet in Git. Het voorbereidingsscript stopt als de uitvoermap al bestaat, zodat bestaande uitsneden niet worden overschreven.

```powershell
python -m dataset.util.prepare_classifier_dataset
```

De huidige annotaties leveren 808 trainingsuitsneden en 202 validatie-uitsneden op. Alle 15 klassen hebben voorbeelden in beide sets. Uitsneden uit dezelfde bronafbeelding kunnen wel in beide sets terechtkomen; validatiescores meten daardoor niet betrouwbaar hoe het model op volledig nieuwe bronafbeeldingen presteert. Het oudere script `src/dataset/util/crop_from_labelstudio.py` maakt een andere, ongesplitste map (`ml_data/new_symbols_operators_dataset/`). **Let op:** dat script verwijdert zijn uitvoermap eerst als die al bestaat.

Het CNN gebruikt RGB-afbeeldingen van 128 × 128 pixels, batchgrootte 32 en maximaal 25 epochs. Het berekent klassegewichten en gebruikt early stopping, een checkpoint en een lagere leersnelheid bij stagnerende validatie. De scripts schakelen CUDA voor dit model uit.

Wanneer de datamap aanwezig is, start de training met:

```powershell
python -m symbol_classifier.own_train
```

Dit schrijft `class_mapping.json`, `symbol_classifier.keras` (beste checkpoint) en `symbol_classifier_final.keras`. De `.keras`-bestanden worden lokaal opgeslagen en door Git genegeerd. Voor inferentie geef je een uitsnede als argument mee:

```powershell
python -m symbol_classifier.own_inference ml_data/symbols_and_operators/classifier/val/class_5/b4b8af9d-IMG_2129_101.png
```

Evaluatie met `python -m symbol_classifier.assess` vereist ook `symbol_classifier_final.keras`. Het script schrijft `confusion_matrix.png` en toont een grafiek.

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

Het Streamlit-dashboard evalueert een geselecteerd model en toont accuracy, balanced accuracy, macro-F1, precision en recall per klasse, normaliseerbare confusion matrices voor training en validatie, de verkeerd geclassificeerde afbeeldingen en inference op een uitsnede. De modelselector bovenaan bestuurt zowel de getoonde resultaten als inference. De dataset-tab toont de klassebalans als cirkeldiagram en tabel voor de trainingsset, validatieset of beide samen. In **Resize vergelijking** kun je twee train- of validatiebeelden selecteren, ze met de modelresize of een alternatieve interpolatiemethode naar `128×128` schalen en daarna een versterkte diff, rood-cyaan-overlay en gelijkenismaten bekijken. De tab **Training runs** toont de verhouding tussen het aantal gebruikte trainingsafbeeldingen en de gemiddelde validatie-accuracy over de seeds. In de inference-tab kun je direct uit relevante projectmappen kiezen of zelf een bestand uploaden:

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

Nieuwe trainingen schrijven daarnaast `history.csv` en TensorBoard-logs onder `runs/classifier/<tijdstip>/`. Voor de curves per epoch en het volledige overzicht van alle runs gebruik je TensorBoard:

```powershell
python -m tensorboard.main --logdir runs
```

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

De klasseverdeling van de actuele trainingsdataset (`ml_data/symbols_and_operators/classifier/`) kun je vanuit de projecthoofdmap zo bekijken:

```powershell
python -m dataset.analysis.class_distribution
```

### Mogelijke verbeteringen aan de classifier

De volgende punten zijn geschikte experimenten om de prestaties en generalisatie van het huidige model te verbeteren:

1. **Behoud de beeldverhouding van uitsneden.** De datalader schaalt iedere uitsnede direct naar 128 × 128 pixels. Daardoor worden smalle symbolen zoals `1` en brede symbolen zoals `=` vervormd. Vul de uitsnede eerst aan tot een vierkant met de achtergrondkleur en verklein hem daarna.
2. **Voeg meer onafhankelijke bronafbeeldingen toe.** De huidige 1.010 uitsneden komen uit slechts twee bronafbeeldingen. Nieuwe afbeeldingen voegen variatie toe in handschrift, pennen, belichting en papier. Dit levert waarschijnlijk de grootste verbetering op en maakt een validatieset per bronafbeelding mogelijk.
3. **Experimenteer met `GlobalAveragePooling2D`.** De huidige `Flatten()` zet de laatste feature maps om in veel invoerwaarden voor de dense laag, waardoor een groot deel van de modelgewichten daar zit en het risico op overfitting toeneemt. Vergelijk deze architectuur met een variant die `GlobalAveragePooling2D()` gebruikt.
4. **Voeg lichte helderheids- en contrastvariatie toe.** Kleine variaties maken het model minder gevoelig voor scans en wisselende belichting. Houd de grenzen klein, zodat de inkt zichtbaar en het label geldig blijft.
5. **Bied klassen evenwichtiger aan tijdens training.** Klassegewichten corrigeren de loss, maar vaak voorkomende klassen worden nog steeds vaker aan het model getoond. Vergelijk de huidige aanpak met balanced sampling of extra augmentatie voor minder voorkomende klassen.

Een logisch eerste experiment combineert ongeveer 10% extra ruimte rond ieder begrenzingskader, behoud van de beeldverhouding en een willekeurige rotatie van maximaal 5 graden. Pas augmentatie alleen op de trainingsset toe. Gebruik geen horizontale of verticale spiegeling en vermijd grote rotaties, omdat daarmee de betekenis van symbolen kan veranderen. Houd de bestaande validatieset ongewijzigd tijdens een vergelijking, zodat het effect van iedere aanpassing meetbaar blijft.

`dataset.analysis.duplicate_detection` en `dataset.analysis.image_sizes_aspect_ratios` gebruiken nog de oudere, ongesplitste map `ml_data/new_symbols_operators_dataset/` als invoer.

## Logboek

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
