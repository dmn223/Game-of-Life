# Dataset simplu pentru Deliverable 3

Primul pas este generarea datelor. Nu există încă o rețea antrenată.
Experimentul va estima numărul de celule vii după N iterații în Game of Life.

## Generare

După instalarea dependențelor proiectului, din rădăcina proiectului:

```bash
python scripts/generate_dataset.py
```

Scriptul rescrie `datasets/game_of_life/generations.csv` și `metadata.json`.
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
