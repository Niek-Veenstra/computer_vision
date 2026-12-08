# AI Scanner Client

## Raspberry Pi touchdisplay · 720 × 1280

Voor een staand touchscherm is er een aparte app met dezelfde functies als de
desktop-app. Start deze in de grafische sessie op de Pi:

```sh
uv sync --extra desktop --extra pipeline
./scanner touch
```

De app opent op volledig scherm. Gebruik `./scanner touch --windowed` om de
interface in een venster van 720 × 1280 te testen. Stel de schermoriëntatie in de
Pi-desktop in op staand; de app draait het scherm of camerabeeld niet zelf.

Voor een aanklikbare snelkoppeling op het bureaublad en in het applicatiemenu:

```sh
./install-touch-shortcut.sh
```

Klik daarna op **AI Scanner Touch**. De snelkoppeling voert `start-touch.sh` uit,
dat vanuit de projectmap de touch-app opent zonder terminalvenster. De bestaande
`.venv` en `.env` worden gebruikt. Bij startproblemen staat de uitvoer in
`.state/touch.log`. Als de desktop om toestemming vraagt, kies **Uitvoeren** of
**Vertrouwen en starten**. Voer de installatie opnieuw uit als je de projectmap
verplaatst; verwijder dan eerst de oude snelkoppelingen.

De bureaubladsnelkoppeling start met automatisch herstarten ingeschakeld. Dit kan
ook vanuit een terminal met `./scanner touch --dev` (of met `--windowed` erbij).
Bij wijzigingen aan Pythoncode of `.qss`/`.tcss` onder `src/ai_scanner_client`
sluit de app eerst de camera en lopend achtergrondwerk, en start daarna opnieuw.
Bestanden onder `.state/`, modellen en logs veroorzaken geen herstart.
Een syntaxfout wordt gelogd; na de volgende codewijziging probeert de app opnieuw.
De opgeslagen modelkeuze blijft behouden, maar een actieve scan of opnamesessie
wordt niet hervat. **Afsluiten** stopt ook de bestandsbewaking.
Gebruik `./scanner touch` of `./start-touch.sh --no-dev` zonder automatisch herstarten.

- **Scannen:** kies objectdetectie, segmentatie of de volledige YOLO + Keras-pipeline.
  Tijdens het scannen vult het camerabeeld bijna het hele scherm, met alleen
  **Terug** en **Bevestigen**. Tik eenmaal op **Bevestigen** om het beeld stil te
  zetten en te controleren; tik nogmaals om op te slaan. Tik op het stilstaande
  beeld om opnieuw te scannen. **Terug** stopt zonder op te slaan. Na afloop
  keert de app terug naar het scherm waar je de scan startte.
- **Sessies:** start een opnamesessie, kies een marker en tik op
  **Geselecteerde marker scannen**. De app gaat naar het camerabeeld; na bevestigen
  is het resultaat bij de marker beschikbaar. Rond de sessie hier af.
- **Instellingen:** kies en bevestig expliciet een classifier, selecteer een
  bewaard YOLO-model of configureer detectorgewichten, taak, confidence en beeldmaat.
  Hier staan ook het regelkader en de backendcontrole. Veeg om verder te scrollen.

Scroll met één vinger door omhoog of omlaag te slepen; dubbelklikken is niet nodig.
Dit werkt ook op displays die aanrakingen als muisbediening doorgeven, en over
invoervelden zonder tijdens de veeg het toetsenbord te openen. De scan- en
sessiepagina scrollen mee als de beschikbare schermhoogte kleiner is.
De brede schuifbalk rechts is ook direct te verslepen.

De knoppen zijn groot genoeg voor aanraakbediening. Tekstvelden voor modelpaden,
architectuur en trainingsrun openen een eigen schermtoetsenbord. Numerieke velden
hebben grote pijltjes en openen bij aantikken ook het schermtoetsenbord;
modelkeuzes werken via aanraaklijsten. Een fysiek toetsenbord
is voor deze bediening niet nodig. **Afsluiten** sluit de camera en wacht op lopend
achtergrondwerk. De bestaande `desktop`- en `tui`-apps blijven beschikbaar.

Lokale Raspberry Pi-client voor symboolherkenning en communicatie met de scanner-API.

## App openen en hulp

```sh
./scanner          # Toon de beschikbare opdrachten
./scanner start    # Open de app
./scanner tui      # Open de terminal-app
./scanner desktop  # Open de PySide6 desktop-app
./scanner --help   # Toon hulp (ook zonder Python-omgeving)
./scanner cli-help # Toon alle CLI-opties
```

Het script gebruikt de projectomgeving (`.venv`) of, indien beschikbaar, `uv`.
Met `./scanner OPDRACHT --help` zie je de opties van een specifieke opdracht.
Je kunt het script ook vanuit een andere map via het volledige pad aanroepen.
Sluit de terminal-app met `q` of `Ctrl+C`; sluit bij de desktop-app het venster.

## Twee interfaces

De client heeft twee implementaties met dezelfde modellen, selectie en backendservices:

```text
src/ai_scanner_client/
  interfaces/
    textual/     # Bestaande terminal-app en terminalpreview
    pyside6/     # Native desktop-app met echte camerabeelden
  camera/        # Gedeelde camera-adapters en herkenningspreview
  inference/     # Gedeelde YOLO/Keras-inference
  scanning/      # Gedeelde opnamesessies en markerupdates
```

De oude `ai_scanner_client.tui`-imports blijven beschikbaar als compatibiliteitslaag.
`./scanner start` blijft de terminal-app openen; `./scanner desktop` kiest expliciet de desktop-app.

### PySide6 desktop starten

Gebruik de bestaande projectomgeving en installeer de desktop-extra samen met de
inference- en camera-extra die je gebruikt, op de Pi bijvoorbeeld:

```sh
uv sync --extra desktop --extra pipeline --extra camera-picamera2 --locked
./scanner desktop
```

Voor een USB-camera gebruik je `--extra camera-opencv` en
`PI_CLIENT_CAMERA_BACKEND=opencv`. Qt tekent het beeld zelf en heeft geen OpenCV-GUI nodig.
De desktop-extra gebruikt PySide6 Essentials 6.7, waarvan de ARM64-wheels passen bij
Debian 12 / glibc 2.36 op deze Pi. Voor de X11-plugin is ook `libxcb-cursor0` nodig:

```sh
sudo apt-get install libxcb-cursor0
```

Start de desktop-app in de grafische Pi-sessie, bijvoorbeeld via het bureaublad of VNC.
Een gewone SSH-terminal levert geen grafische desktop; gebruik daar de Textual-implementatie.

### Desktopmodi voor YOLO-tests

Bovenaan links staat **Modus**. De desktop start in **Alleen objectdetectie · YOLO**:

- **Alleen objectdetectie · YOLO** toont boxes, de YOLO-klassen en hun confidence.
- **Alleen segmentatie · YOLO** toont ook gekleurde, transparante objectmaskers.
- **Volledige pipeline · YOLO + Keras** classificeert de gevonden objecten met Keras
  en maakt de opnamesessie- en markerbediening beschikbaar.

De eerste twee modi laden uitsluitend YOLO, zonder Keras/TensorFlow of backendverzoeken.
Selecteer expliciet een bundle, kies de gewenste modus en druk op **Camera openen**.
**Controleer / Spatie** zet het resultaat stil en **Bevestigen / Enter** bevestigt alleen
het lokale testresultaat; er wordt geen marker bijgewerkt.

In alle desktopmodi, inclusief **Volledige pipeline · YOLO + Keras**, staat
**Regelkader** standaard aan: een geel kader van 85%
van de beeldbreedte en 25% van de beeldhoogte. Plaats één complete regel binnen dit
kader. Alleen die uitsnede gaat naar YOLO; boxes en maskers verschijnen daarna op de
juiste plaats in het volledige camerabeeld. Het gebied buiten het kader is donkerder.
De kleine LIVE-weergave toont hetzelfde kader om te kunnen blijven richten.

Met **Breedte** en **Hoogte** pas je het kader aan voordat je de camera opent.
Ook bij markerherkenning gebruikt de volledige pipeline uitsluitend het ingestelde
kader: YOLO detecteert daarbinnen en Keras classificeert de gevonden objecten.
Tijdens een opnamesessie kun je het kader tussen twee markeropnamen aanpassen.
Stop de preview om de maten te wijzigen. Zet **Alleen binnen kader herkennen** uit
om dezelfde modus op het hele beeld te vergelijken. Het kader verandert de gekozen
modelgewichten, confidence of YOLO-beeldmaat niet.

Voor segmentatie zijn daadwerkelijk getrainde segmentatiegewichten nodig. Stel via
**Detector instellen** het juiste `.pt`-bestand en taak `segment` in, vul architectuur
plus trainingsrun in en druk op **Detector opslaan**. Detectie gebruikt taak `detect`.
De app controleert de opgeslagen taak en het modeltype; een detectiemodel wordt niet
door het kiezen van een modus omgezet in een segmentatiemodel. Gewichten en instellingen
blijven beheerd via de geselecteerde registrybundle. De classifierbestanden in zo'n
bundle worden in de YOLO-testmodi niet geladen.

Selecteer links expliciet een classifierbundle. Je kunt de detectorgewichten,
architectuur, trainingsrun, taak, confidence en YOLO-beeldmaat instellen. De knop
**Camera openen** werkt zonder backendverbinding. Voor markerupdates kies je **Volledige pipeline · YOLO + Keras**, controleer je
de backend en start je een opnamesessie, waarna je een marker kiest en op
**Preview geselecteerde marker** klikt. Selecteren alleen maakt geen opname.

Het camerabeeld verschijnt in het venster met bounding boxes; labels en confidences
staan eronder. **Controleer / Spatie** zet het resultaat stil, **Bevestigen / Enter**
slaat het resultaat op, **Opnieuw / R** hervat en **Stoppen / Esc** annuleert.
In de losse cameramodus bevestig je alleen een lokaal resultaat. In een opnamesessie
wordt pas na bevestiging de marker bijgewerkt. Sluit het venster om af te sluiten;
de app wacht op lopend werk en ruimt camera en verbinding op.

Modelhashing, model laden, inference en HTTP draaien buiten de GUI-thread. De GUI
ontvangt alleen het nieuwste `QImage`-frame en bouwt geen videowachtrij op. De
[Qt-threaddocumentatie](https://doc.qt.io/qtforpython-6.8/PySide6/QtCore/QThread.html)
beschrijft waarom widgets uitsluitend in de GUI-thread worden bijgewerkt.

Voor een test zonder scherm:

```sh
QT_QPA_PLATFORM=offscreen .venv/bin/pytest -q tests/test_desktop.py
```

## Installatie

Voor een Raspberry Pi met een werkende, lokaal geïnstalleerde Picamera2 gebruik je
de systeem-Python en geef je de projectomgeving toegang tot de systeempakketten:

```sh
uv venv --python /usr/bin/python3 --system-site-packages
uv sync --extra pipeline --extra camera-picamera2
```

Maak deze omgeving aan voordat je dependencies installeert. Een bestaande omgeving
met een andere Python-versie moet eerst worden verplaatst. De extra
`camera-picamera2` houdt NumPy en OpenCV compatibel met de camera-extensies van het
besturingssysteem; Picamera2 zelf wordt uit de bestaande systeeminstallatie gebruikt.

Installeer alleen de classifierondersteuning met:

```powershell
uv sync --extra tensorflow
```

Installeer de volledige YOLO → CNN-pipeline met:

```powershell
uv sync --extra pipeline
```

## Model selecteren

Deployable modellen staan als bundles direct onder `models/`. Vernieuw de registry,
bekijk de geldige bundles en selecteer expliciet een model:

```powershell
uv run ai-scanner-client models refresh
uv run ai-scanner-client models select cnn_v1-baseline
```

De selectie wordt lokaal bewaard en nooit automatisch vervangen door een nieuwere run.

## Inference

Classificeer één al uitgesneden symbool:

```powershell
uv run ai-scanner-client predict path/to/symbol.png
```

Detecteer en classificeer alle symbolen op een volledige pagina:

```powershell
uv run ai-scanner-client predict-page path/to/page.jpg
```

De confidence-drempel komt standaard uit het modelmanifest. Een tijdelijke override kan
zonder het manifest te wijzigen:

```powershell
uv run ai-scanner-client predict-page path/to/page.jpg --confidence 0.4
```

Leg op een Raspberry Pi direct één cameraframe vast en voer daar de volledige pipeline
op uit met:

```powershell
uv run ai-scanner-client predict-camera
```

Deze opdracht gebruikt standaard `PI_CLIENT_CAMERA_BACKEND=picamera2` en de camera-,
resolutie- en warmupinstellingen uit `.env`. De camera wordt geopend, één keer op
volledige ingestelde resolutie getoond en ook bij een inferencefout weer gesloten.
Plaats één horizontale reeks volledig binnen het groene kader. Druk op spatie of Enter
om alleen het kader vast te leggen, of op Escape om te annuleren. De tijdelijke crop
wordt na afloop verwijderd. Gebruik `--no-preview` voor een directe headless capture.

De Textual-app heeft daarnaast bij **Sequence scanner** een knop **Open camera
preview**. Het resultaat verschijnt als een van links naar rechts opgebouwde sequence,
terwijl de JSON-uitvoer ook alle losse boxes en confidences behoudt. De breedte en
hoogte van het kader zijn instelbaar met
`PI_CLIENT_PREVIEW_GUIDE_WIDTH_RATIO` en
`PI_CLIENT_PREVIEW_GUIDE_HEIGHT_RATIO`.

De JSON-uitvoer bevat de gebruikte classifier- en detectorarchitectuur en run, de
afbeeldingsafmetingen en per detectie de bounding box, detector-confidence en
classificatievoorspelling.

Een pipelinebundle gebruikt dezelfde classifiergegevens als een gewone bundle en
voegt een detectorsectie aan `manifest.json` toe:

```json
{
  "detector": {
    "format": "ultralytics",
    "architecture": "yolo11n",
    "runId": "symbol-detector4",
    "modelFile": "detector.pt",
    "confidenceThreshold": 0.25,
    "imageSize": 960,
    "maxDetections": 500,
    "modelSha256": "<sha256>"
  }
}
```

Het detectorbestand moet, net als het Keras-model en de class mapping, in dezelfde
directe bundlemap staan.

### Marker preview met herkenning

Een marker selecteren maakt geen opname. Klik daarna op **Open marker preview**.
De camera verschijnt binnen het Textual-dashboard met bounding boxes en een
leesbare lijst van herkende symbolen en confidences. Het grote beeld toont het
laatst geanalyseerde frame; het kleine **LIVE**-beeld helpt bij richten.
Ook **Sequence scanner → Open camera preview** gebruikt dit ingebouwde scherm.

- **Spatie / Controleer** zet het getoonde herkenningsresultaat stil.
- **Enter / Opslaan** bevestigt de reeks van links naar rechts en werkt de marker bij.
- **R / Opnieuw** hervat de bewegende preview.
- **Escape / Annuleren** sluit de preview zonder de marker te wijzigen.

De weergave gebruikt gekleurde terminalcellen en werkt daarmee ook via SSH en tmux,
zonder browser, poorttunnel of grafische desktopsessie. De resolutie is lager dan
bij een gewoon cameravenster. De weergave blijft begrensd op 80 × 24 cellen en
maximaal vier verversingen per seconde om de Pi en SSH/tmux te ontlasten. Een
stilgezet beeld wordt alleen bij een formaatwijziging opnieuw getekend.
Labels en confidences staan ook als tekst onder het beeld. Een terminal met
truecolor geeft de beste kleuren.

Zonder detector gebruikt de markerpreview een centraal kader voor één symbool met
de Keras-classifier. Modellen worden hergebruikt; camera-inference en het omzetten
van frames naar terminalkleuren draaien buiten de Textual UI-loop.
De losse CLI-opdracht `predict-camera` gebruikt nog een OpenCV-venster als preview.

### Wisselen tussen bewaarde YOLO-modellen

Kies bij de gewenste classifier onder **Bewaarde YOLO-modellen** (desktop), of in
de YOLO-keuzelijst (terminal), een architectuur/trainingsrun. Klik daarna op
**Dit YOLO-model gebruiken**. Alleen een keuze aanklikken activeert niets.
De actieve detector en run blijven zichtbaar in de app. Stop eerst de preview en
rond een eventuele opnamesessie af; de volgende preview laadt de gekozen detector.
De classifier, confidence en YOLO-beeldmaat blijven bij het wisselen gelijk.

Nieuwe detectoren opslaan bewaart ook de vorige keuze in `detectors.json` binnen
de classifierbundle. Gewichten blijven bij de bundle, buiten Git. De keuze blijft
na herstart behouden. Ontbrekende of beschadigde historische gewichten worden
niet aangeboden; bij een mislukte wissel blijft de bestaande detector actief.

### Classifier en objectdetector instellen

Kies in de terminalinterface de Keras-classifier in de modellijst. Vul onder
**Configure YOLO for highlighted classifier** het pad naar de YOLO-gewichten,
de architectuur en trainingsrun in, en vul als taak `detect` of `segment` in.
**Save detector** kopieert de gewichten naar dezelfde bundle en bewaart de instellingen
met SHA-256-controle. De bestaande confidence- en afbeeldingsinstellingen blijven behouden.
Selecteer de bundle met **Select** om deze combinatie blijvend te gebruiken.
De paginascanner gebruikt beide modellen; losse markerherkenning gebruikt de classifier.

Het kan ook via de CLI (gebruik het gewenste ID uit `models list`):

```sh
ai-scanner-client models configure-detector <MODEL_ID> ~/symbol-detector-best.pt \
  --architecture yolo11n --run-id symbol-detector4 --task detect --image-size 640
ai-scanner-client models select <MODEL_ID>
```

De CLI accepteert ook `--confidence` (standaard 0.25) en `--task segment`.
Configureren verandert de actieve selectie niet. Modelbestanden blijven buiten Git.

### Objectsegmentatie gevolgd door classificatie

De client ondersteunt twee afzonderlijke modellen in één geselecteerde bundle:
een Ultralytics YOLO-segmentatiemodel (`.pt`) en een Keras-classificatiemodel
(`.keras`) met class mapping. Zet in de bestaande `detector`-sectie van het
manifest `"task": "segment"` en verwijs met `modelFile` naar het segmentatiemodel.
De classifier blijft ingesteld via de bovenste `modelFile` en `classMappingFile`.
Beide modellen worden één keer geladen en hergebruikt.

Elk objectmasker wordt uitgesneden binnen zijn bounding box. Pixels buiten het
masker worden wit; daarna krijgt de classifier RGB-invoer, direct bilineair
verkleind naar 128 × 128, als float32 zonder extra normalisatie. Het aan te leveren
classificatiemodel moet bij deze preprocessing passen. De objectklassen uit het
segmentatiemodel worden niet gebruikt als uiteindelijke classificatie.

Een segmentatiebundle geeft een fout als er objecten zonder maskers terugkomen.
Bestaande manifests zonder `task` blijven rechthoekige detectie gebruiken.
Na het plaatsen van de bestanden kun je de bundle expliciet selecteren via
`ai-scanner-client models select <MODEL_ID>` en de bestaande paginascans gebruiken.
Zie ook de [Ultralytics predict-documentatie](https://docs.ultralytics.com/modes/predict/)
voor segmentatiemaskers en RGB-invoer.

## Lokale detector-evaluatie

Gebruik de expliciet geselecteerde registrybundle om YOLO-detectie op lokale
train/val/test-mappen te vergelijken, zonder camera, Keras of backendverzoeken:

```sh
./scanner evaluate-detector ../machine_learning/dataset_yolo \
  --output .state/evaluations/mijn-run --image-size 640 --image-size 960
```

De outputmap moet nieuw zijn. Je krijgt precision/recall bij IoU 0.5 en confidence
0.1/0.25/0.5, alle voorspellingen en voorbeeldbeelden (groen: labels, rood: voorspellingen).
Ontbrekende splits worden expliciet gemeld; validatie wordt niet als onafhankelijke
testset voorgesteld. Dit is een bounding-boxevaluatie, geen segmentatie of mAP.

Met `--full-pages` worden losse afbeeldingen onder `images/` en labels onder `labels/`
beoordeeld; daarbij worden alle geannoteerde cijfer/operator-klassen als `symbol`
geteld. `--max-detections 2000` maakt een tijdelijke evaluatie-override mogelijk.
Beide opties wijzigen geen actieve model- of camera-instellingen.

## Camerabeeld en foutdiagnose

Picamera2 gebruikt voor deze client `BGR888`: ondanks die naam levert dat in Python
RGB-bytes, passend bij PIL en de inference-preprocessing. `RGB888` zou BGR leveren
([Picamera2-handleiding](https://datasheets.raspberrypi.com/camera/picamera2-manual.pdf),
sectie 4.2.2.2). Op camera's met autofocus stelt de client expliciet continue
autofocus met volledig scherpstelbereik in. `PI_CLIENT_CAMERA_AUTOFOCUS=false`
schakelt die automatische instelling uit; vaste-focuscamera's worden overgeslagen.
Herstart de desktop-app om gewijzigde cameraconfiguratie toe te passen.

Klik tijdens een mislukte herkenning op **Testbeeld bewaren / D**, ook als er nul
boxes worden gevonden. Dit bewaart onder `.state/diagnostics/<tijdstip>/`:

- `frame.png`: het oorspronkelijke RGB-camerabeeld zonder boxes of verduistering;
- `inference-input.png`: de YOLO-uitsnede binnen het regelkader, of het hele beeld;
- `preview.png`: de getoonde overlay;
- `prediction.json`: de beschikbare voorspelling en modelidentiteit, zonder API-key.

Bewaar bij voorkeur één beeld van de slecht herkende papierregel en één met de
onterechte kamerdetecties. Er wordt daarmee geen marker bijgewerkt of beeld verstuurd.

## Spatial MLP en exponenten

Een modelbundle kan naast YOLO en de CNN een spatial MLP bevatten. De pipeline
gebruikt YOLO-boxes voor beide vervolgstappen: de CNN classificeert crops, de MLP
classificeert geometrische symboolparen. Een assembler combineert de labels en
relaties tot LaTeX, bijvoorbeeld `2^{3}+5`. Camera-preview en markerupdates behouden
 deze formule. Bundles zonder MLP blijven de bestaande herkenning gebruiken.

Koppel expliciet een getraind model en het bijbehorende `final.schema.json`:

```sh
ai-scanner-client models configure-spatial MODEL_ID /pad/final.keras /pad/final.schema.json 20261208-121612-871647 --confidence 0.6
```

Herstart daarna de camerasessie zodat de pipeline opnieuw wordt geladen. Deze
opdracht bewaart de CNN, YOLO en geselecteerde bundle, kopieert de MLP-artifacts,
controleert schema/modelvorm en registreert de SHA-256. `models list` rapporteert
`hasSpatial`. Het model wordt eenmaal per pipeline geladen, niet per cameraframe.
De acht features en hun volgorde zijn identiek aan de training; uitvoerindices
zijn `RIGHT`, `SUPERSCRIPT`, `NONE`. De feature-implementatie staat in
`inference/spatial_features.py`; wijzigingen vereisen een nieuwe schemaversie en
moeten met de training worden afgestemd.

Per bron worden maximaal vier nabije kandidaten rechts geselecteerd; overgeslagen
symbolen op dezelfde verbindingslijn worden uitgesloten. Voorspellingen worden
gebatcht. Alleen positieve relaties boven de confidence-drempel worden gebruikt,
met maximaal een voorganger en een opvolger per relatietype. `NONE` maakt geen
verbinding. Losse onderdelen blijven zichtbaar, gescheiden door `\quad`, met een
waarschuwing; dit is geen garantie dat de complete formule correct is.

`PagePrediction` bevat `spatialArchitecture`, `spatialRunId`, `relations` (indices
in `detections`, probabilities en `accepted`), `expressionWarnings` en `sequence`.
De desktop toont waarschuwingen; diagnostische JSON bewaart alle relaties.
Deze eerste parser ondersteunt opvolging en exponenten, inclusief exponentketens.
Breukstructuren, subscripts en wortelinhoud worden nog niet gereconstrueerd.
Een wortelsymbool wordt als `\sqrt{\square}` met waarschuwing weergegeven.
