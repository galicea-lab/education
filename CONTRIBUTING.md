# Wytyczne dotyczące wnoszenia wkładu (Contributing Guidelines)

Dotyczy niezależnie rozwijanego forka (-pl), a nie oryginalnego projektu.
W grudniu 2026 nastąpiło rozłączenie projektów z uwagi na duże zmiany eykonane w polskiej wersji.

Dziękujemy za zainteresowanie rozwojem projektu **Frappe Education (fork Galicea)**! Praca społeczności jest kluczowa dla utrzymania wysokiej jakości oprogramowania.

---

## 1. Kodeks Postępowania (Code of Conduct)

Oczekujemy, że wszyscy uczestnicy projektu zachowają szacunek, profesjonalizm i otwartość na dyskusję merytoryczną.

---

## 2. Gdzie toczy się rozwój projektu?

* **GitHub ([github.com/galicea-lab/education](https://github.com/galicea-lab/education))** zawiera wyłącznie **wydane wersje produkcyjne** (tagi `v*`). Każdy może swobodnie zrobić fork tego repozytorium albo skorzystać z opublikowanych źródeł na warunkach licencji GNU GPL v3 (patrz rozdz. 5).
  Repozytorium na GitHubie jest jednokierunkową kopią wydań - jego zawartość jest zastępowana przy każdym wydaniu, dlatego Pull Requesty zgłoszone na GitHubie nie mogą zostać scalone. Nie zawiera ono gałęzi roboczych ani konfiguracji CI.
* **Aktywny rozwój** prowadzimy na dwóch platformach dostępnych dla zarejestrowanych deweloperów:
  * **Taiga** ([taiga.galicea.org](https://taiga.galicea.org)) - zgłoszenia, kamienie milowe i zadania,
  * **Forgejo** ([code.galicea.org/labc/erpnext-education](https://code.galicea.org/labc/erpnext-education)) - repozytorium źródłowe, Pull Requesty, code review i CI.

Gałęzie robocze i historia commitów żyją wyłącznie w Forgejo. Na GitHub trafia dopiero gotowe wydanie (zob. rozdz. 4.7).

---

## 3. Jak dołączyć do rozwoju projektu?

1. **Zarejestruj się w Taiga** ([taiga.galicea.org](https://taiga.galicea.org)) - możesz użyć konta GitHub.
2. **Poproś o dostęp do Forgejo** ([code.galicea.org](https://code.galicea.org)). Na razie konta w Forgejo zakładamy ręcznie: po rejestracji w Taiga poproś zespół projektu o dodanie do projektu i założenie konta. Automatyczne nadawanie dostępu jest w przygotowaniu.
3. Po uzyskaniu dostępu pracujesz na gałęziach w repozytorium Forgejo (bez forków) - zgodnie z rozdz. 4.

**Zgłaszanie błędów i propozycji:** zakładaj je jako zadania w Taiga. Przed utworzeniem zgłoszenia sprawdź, czy problem nie został już opisany. W opisie błędu podaj wersję (tag `v*`), środowisko, kroki do odtworzenia oraz logi. Przed rozpoczęciem prac nad dużą funkcjonalnością omów jej architekturę z zespołem utrzymującym.

---

## 4. Proces tworzenia kodu i Pull Request

1. **Zadanie w Taiga:** każda zmiana ma zadanie w Taiga z identyfikatorem `TG-<ref>` (np. `TG-123`).

2. **Gałąź robocza** od aktualnego `develop`, według schematu `typ/inicjały/TG-<ref>-opis`:
   ```bash
   git checkout develop
   git pull origin develop
   git checkout -b feature/jw/TG-123-login-validation
   # typy: feature/, fix/, refactor/, docs/, hotfix/
   ```
   Poprawki do już wydanej wersji (hotfix) zakładaj od odpowiedniej gałęzi `version-*`, nie od `develop`.

3. **Commity i tytuł PR** według [Conventional Commits](https://www.conventionalcommits.org/pl/), z identyfikatorem zadania, np.:
   ```text
   fix(auth): poprawiono walidację adresu email w formularzu logowania TG-123
   ```
   PR scalamy metodą *Squash and merge* - tytuł PR staje się komunikatem commita na `develop`.

4. **Jakość kodu i testy** - uruchom lokalnie przed pushem. CI w Forgejo sprawdza składnię Pythona oraz znaczniki AI (rozdz. 4.5); lint `ruff` jest na razie raportowany bez blokowania PR:
   ```bash
   pip install pre-commit && pre-commit install   # jednorazowo
   pre-commit run --all-files                      # black, flake8, prettier, check-yaml, ...
   ruff check .                                    # reguły z pyproject.toml
   ./scripts/run-semgrep.sh                        # frappe/semgrep-rules + python.lang.correctness
   ```
   Testy uruchamiamy przez runner Frappe (wymagane środowisko bench z witryną):
   ```bash
   bench --site <site> run-tests --app education
   # pojedynczy moduł:
   bench --site <site> run-tests --app education --module education.education.doctype.course.test_course
   ```
   * Uwaga: hook `no-commit-to-branch` blokuje commity bezpośrednio na `develop` - zawsze pracuj na gałęzi.
   * Przestrzegaj standardów PEP 8 w nowym kodzie. Nie formatuj masowo istniejącego kodu (np. `black .`, `ruff format .`) w ramach zmian funkcjonalnych - zmiany formatowania zgłaszaj osobnym PR.
   * Nowe pliki źródłowe objęte są licencją projektu (GNU GPL v3, `license.txt`) i zachowują dotychczasową konwencję nagłówka:
     ```python
     # Copyright (c) <rok>, <podmiot>
     # See license.txt
     ```

5. **Kod generowany przez AI:**
   * komentarze dodane lub zmienione przez asystenta AI zaczynają się od znacznika `AI RRRR-MM-DD:` (np. `AI 2026-10-29: ...`),
   * PR z takim kodem otrzymuje etykietę `ai-generated` i podlega szczegółowemu code review,
   * przed wydaniem wersji każdy znacznik jest przeglądany: usuwany albo przepisywany jako zwykły komentarz - wydanie z nieprzejrzanymi znacznikami nie jest publikowane.

6. **Pull Request** w Forgejo do gałęzi `develop`: opisz zakres zmian, sposób sprawdzenia i podaj link do zadania w Taiga. Recenzentem jest owner projektu.

7. **Wydania i publikacja na GitHub:**
   * Wydanie przygotowuje utrzymujący z gałęzi `develop` (lub `version-*-hotfix`): podbija `__version__` w `education/__init__.py`, porządkuje historię zmian i tworzy tag `v*` w Forgejo.
   * Na GitHub trafia wyłącznie snapshot wydania (pełne drzewo z taga `v*`) jako nowy commit i tag na gałęzi `main`. Gałęzie robocze, commity pośrednie i PR-y nie są tam publikowane.
   * Nie umieszczaj w repozytorium sekretów, danych klientów ani adresów wewnętrznych - przed publikacją wydania utrzymujący weryfikują jego zawartość.

---

## 5. Zasady Licencyjne (Licensing & Developer Certificate of Origin)

Projekt jest rozpowszechniany na licencji **GNU General Public License v3** (zob. `license.txt`), zgodnie z oryginałem `frappe/education`, z którego nastąpił fork. Wnosząc wkład, zgadzasz się na udostępnienie go na tej samej licencji.
