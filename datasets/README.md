# Dataset simplu pentru Deliverable 3

Primul pas este generarea datelor. Nu există încă o rețea antrenată.
Experimentul va estima numărul de celule vii după N iterații în Game of Life.

## Generare

După instalarea dependențelor proiectului, din rădăcina proiectului:

```bash
python scripts/generate_dataset.py
```

Scriptul rescrie `datasets/game_of_life/generations.csv`, `generations_100.npz` și `metadata.json`.
În mediul local pregătit pentru acest pas se poate rula și:

```powershell
.\.venv\Scripts\python.exe scripts/generate_dataset.py
.\.venv\Scripts\python.exe -m pytest tests/test_dataset.py tests/test_simulation.py -q
```

Generarea a fost verificată cu Python 3.12, NumPy 2.3.5 și SciPy 1.16.3.

Parametrii sunt constante la începutul scriptului:

- 1.000 de simulări pe grile de 10 × 10;
- 10 pași per simulare, plus generația inițială (11.000 de rânduri);
- densități inițiale de 10%, 20%, 30%, 40% și 50% (probabilități, nu proporții exacte);
- seed-uri 42–1041, pentru reproducerea datelor;
- reguli Conway clasice, vecinătate Moore și margini `wrap`: marginile opuse sunt conectate.

## Ce conține CSV-ul

Fiecare rând reprezintă o generație completă:

| Coloană | Semnificație |
| --- | --- |
| `simulation_id` | Identificatorul simulării |
| `split` | `train`, `validation` sau `test` |
| `seed` | Seed-ul folosit pentru grila inițială |
| `density` | Probabilitatea inițială ca o celulă să fie vie |
| `generation` | 0 = începutul; 1–10 = generațiile simulate |
| `cell_0` … `cell_99` | Grila: 0 = mort, 1 = viu, rând cu rând de la stânga la dreapta |
| `alive_count` | Numărul exact de celule vii în această generație |

`metadata.json` păstrează parametrii și specificația completă a regulilor.
Sunt 700 de simulări pentru antrenare, 150 pentru validare și 150 pentru test.
Toate generațiile unei simulări rămân în aceeași categorie.

## Cum vom folosi datele pentru rețea

Pentru o simulare, intrarea va fi grila de la **generația 0** și valoarea N.
Răspunsul corect va fi `alive_count` de la **generația N** din aceeași simulare.
Avem astfel 10.000 de perechi intrare/răspuns: 7.000 train, 1.500 validation,
1.500 test. Nu sunt 10.000 de simulări independente.

Nu vom da rețelei grila de la generația N: atunci ar avea doar de numărat
celulele, în loc să învețe să prezică evoluția. ID-ul, seed-ul, densitatea și
numărătorile viitoare nu sunt intrări ale modelului.

Acesta este un dataset pilot pentru un singur automat, o dimensiune și N între
1 și 10. Păstrăm inclusiv generațiile goale, stabile sau repetitive, care sunt
rezultate reale ale simulării. Evaluarea ulterioară va trebui să țină cont de ele.

## Antrenarea și compararea MLP-urilor

Din rădăcina proiectului, rulați:

```bash
python scripts/train_mlp.py
```

Scriptul păstrează modelul global `100 → 64 → 100` ca reper și antrenează un
MLP local partajat `9 → 16 → 1`. Pentru fiecare celulă, intrarea este fereastra
3 × 3 formată din celula centrală și cei opt vecini Moore. Se folosesc margini
`wrap`, conform simulatorului. Aceeași rețea locală prezice toate cele 100 de
celule.

Perechile consecutive sunt împărțite per simulare în train, validation și test.
Astfel, modelul local primește 700.000 de ferestre de antrenare provenite din
cele 7.000 de tranziții train; nicio simulare din validation sau test nu ajunge
în antrenare. Dropout-ul de 20% se aplică doar la antrenare. Loss-ul binar
ponderat reduce dezechilibrul dintre stările vie și moartă, iar probabilitățile
sunt recalibrate înainte de pragul 0,5.

Ambele modele rulează autoregresiv pe aceleași simulări test la N=1, 5 și 10.
Raportul include acuratețea celulelor, precizia/recall/F1 pentru celulele vii
și eroarea medie absolută a numărului de celule vii, cu baseline-ul „toate
celulele moarte”. Modelul local este salvat în
`artifacts/game_of_life_local_mlp.npz`; metricile comparației apar în terminal.

## Predicție pentru N introdus de la tastatură

Comanda folosește acum modelul **local 9-64-1** descris mai jos.

```powershell
.\.venv\Scripts\python.exe scripts/predict_mlp.py
```

Scriptul încarcă modelul salvat și alege aleatoriu o simulare din setul de test
cu minimum 25 de celule vii inițial, minimum 10 la generația 10 și minimum
8 grile distincte în generațiile 0–10. ID-ul ales apare în terminal.
Selecția poate repeta un exemplu și nu garantează supraviețuirea după generația 10.
Filtrul este doar pentru demonstrație; evaluarea modelului folosește în continuare
întregul set de test, fără filtrare.
Introduceți N, de exemplu 1, 10, 25 sau 50. Sunt acceptate
numere întregi nenegative; pentru N=0 se afișează grila inițială.
În terminal apar grila prezisă și numărul prezis de celule vii.
Pentru N între 0 și 100 inclusiv apar și grila corectă, numărul real de celule,
procentul celulelor prezise corect și eroarea absolută la numărare, pentru exemplul ales.
Referința este citită din arhiva de mai jos, separat de predicția rețelei.
Nu se reantrenează modelul și nu se rescriu modelul sau raportul.
N nu este limitat la 10, dar timpul de calcul crește cu N, iar precizia
pentru valori mari nu este garantată. Ctrl+C oprește rularea.

## Generații până la 100, stocate compact

`game_of_life/generations_100.npz` conține aceleași 1.000 de simulări,
cu toate generațiile 0–100, în matricea `states` de tip `uint8`, comprimată
fără pierderi. Acces: `states[simulation_id, N]` returnează grila de 10 × 10.
Cele 101.000 de grile ocupă aproximativ 10 MB în memorie și mult mai puțin pe disc.
ID-urile, seed-urile, regulile și separarea train/validation/test sunt aceleași.

CSV-ul păstrează generațiile 0–10 pentru antrenare, fără schimbarea exemplelor
sau distribuției lor. Arhiva extinsă servește comparației cu simulatorul;
scriptul de antrenare nu o folosește. Extinderea nu reantrenează și nu modifică
modelul salvat, deci nu schimbă predicțiile sale. Nu îmbunătățește precizia
pentru N mare, ci permite măsurarea ei corectă.

```python
import numpy as np
with np.load("datasets/game_of_life/generations_100.npz", allow_pickle=False) as data:
    grila = data["states"][932, 20]
```

## Model local pentru predicții până la 100 de generații

Modelul global 100-64-100 este păstrat ca experiment inițial. Scriptul interactiv
folosește `artifacts/game_of_life_local64_mlp.npz`: 9 intrări (vecinătatea 3x3),
64 de neuroni ReLU și o ieșire sigmoid pentru celula centrală. Aceeași rețea
este aplicată simultan tuturor celulelor, cu margini wrap și prag 0,5.
Inferența utilizează exclusiv ponderile neuronale, fără simulator sau răspunsuri din dataset.
Grila de referință este încărcată separat doar pentru afișare și evaluare.

```powershell
.\.venv\Scripts\python.exe scripts/train_local_mlp.py
```

Antrenarea extrage vecinătățile și etichetele din perechile train ale CSV-ului
(generațiile 0–10). Elimină duplicatele, fără a extinde datasetul: setul train
conține deja toate cele 512 configurații binare posibile. Fiecare configurație
are aceeași pondere, evitând dominarea exemplelor cu celule moarte. Adam și
backpropagation sunt reutilizate din MLP-ul existent, fără dropout sau ponderare
suplimentară a claselor. Seed: 42, 3.000 epoci, learning rate 0,01.

Seturile train și validation provin din simulări distincte, dar ambele acoperă
aceleași 512 vecinătăți. Validarea locală nu măsoară generalizarea la configurații
locale nevăzute; experimentul învață regula locală completă. Testul verifică
evoluțiile a 150 de grile inițiale separate, la fiecare generație 1–100.

Rezultat verificat: **150/150 de grile exacte la fiecare pas**, 100% acuratețe
pe celule, recall 100% pentru celulele vii și eroare medie de numărare 0.
Raport: `artifacts/game_of_life_local64_mlp.json`. Rezultatele se referă la
Game of Life binar, 10x10, wrap; alte reguli necesită un nou experiment.
