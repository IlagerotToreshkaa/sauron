# Как опубликовать Sauron: GitHub → Zenodo → ORCID

Всё, что нужно, чтобы проект стал цитируемым артефактом с собственным DOI. Аффилиация и статус студента **не требуются**.

---

## Шаг 0. Лицензия (2 минуты)

Без лицензии код формально «все права защищены», и его никто не сможет легально использовать. Для такого проекта оптимален MIT.

Создай файл `LICENSE` в корне проекта и вставь:

```
MIT License

Copyright (c) 2026 Toregali Seidegaliev

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

---

## Шаг 1. Git и GitHub (15 минут)

```powershell
cd C:\Users\Toregali Seidegali\Desktop\Sauron
git init
git add .
git status          # ПРОВЕРЬ список перед коммитом
git commit -m "Sauron 0.4.2: passive RF threat detection, replay analyser"
```

Создай пустой репозиторий на [github.com/new](https://github.com/new) — имя `sauron`, **без** README/license (они уже есть), публичный.

```powershell
git remote add origin https://github.com/<твой-логин>/sauron.git
git branch -M main
git push -u origin main
```

### Что НЕ должно попасть в репозиторий

`.gitignore` уже настроен, но проверь глазами `git status`:

- `SauronAnalyzer/` — встроенный Python, 30+ МБ, не нужен;
- `_pip_tmp/` — мусор от установки;
- `SauronAnalyzer.zip` — бинарный дистрибутив, 34 МБ;
- `*.bin`, `*.npy`, `*.wav` — записи IQ (могут быть гигабайты и содержать реальные сигналы).

Если что-то из этого уже попало в индекс: `git rm -r --cached <путь>`.

---

## Шаг 2. Релиз (5 минут)

На GitHub: `Releases` → `Draft a new release` → тег **`v0.4.2`** → заголовок `Sauron 0.4.2` → описание (можно скопировать раздел «Реализовано» из README) → `Publish release`.

Тег обязателен: Zenodo создаёт DOI именно на релиз, а не на ветку.

---

## Шаг 3. Zenodo → DOI (10 минут)

1. [zenodo.org](https://zenodo.org) → `Sign up` → **Sign in with GitHub** (проще всего).
2. В меню `Settings` → `GitHub` → найди `sauron` → включи переключатель `ON`.
3. Вернись в репозиторий, создай ещё один релиз (или отредактируй существующий и переопубликуй) — Zenodo подхватит его автоматически.
4. В Zenodo появится запись с **DOI вида `10.5281/zenodo.XXXXXXX`**.

Метаданные возьмутся из `.zenodo.json` и `CITATION.cff`, которые уже лежат в проекте. Если чего-то не хватает — отредактируй запись на Zenodo вручную.

После этого в README добавь строку:

```markdown
[![DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.XXXXXXX.svg)](https://doi.org/10.5281/zenodo.XXXXXXX)
```

---

## Шаг 4. ORCID (5 минут)

[orcid.org/register](https://orcid.org/register):

- имя `Toregali`, фамилия `Seidegaliev`;
- **Also known as:** `Сейдегалиев Торегали Даулетович; Т.Д. Сейдегалиев; Toregali Dauletovich Seidegaliev`;
- видимость — **Public**;
- аффилиацию можно не заполнять сейчас — добавишь, когда решишь, указывать ли фирму.

Импорт работ:
- `Works` → `Add` → `Search & link` → **Crossref** → DOI `10.32743/UniTech.2025.133.4.19754`;
- `Works` → `Add` → `Search & link` → **Zenodo** → выбрать Sauron (после того как он там появится);
- статью 2023 года добавить вручную (`Add manually` → `Conference paper`).

В `CITATION.cff` раскомментируй строку `orcid:` и вставь свой iD.

---

## Шаг 5. Google Scholar и eLIBRARY (по желанию)

Делаются после ORCID, чтобы было куда сослаться.

- **Scholar:** `Affiliation` → название фирмы или `Independent Researcher`. Статьи добавляются вручную (тексты — в `profile-pack.md`).
- **eLIBRARY:** регистрация → SPIN-код → привязать статьи 2023 и 2025 годов.

---

## Итог

Через час у тебя будет:

1. публичный репозиторий с кодом и тестами;
2. **DOI на проект** — Sauron становится цитируемым;
3. ORCID, куда автоматически подтянуты и статья, и софт;
4. README, по которому любой желающий запустит `self-test` за две минуты.

Это ровно тот набор, который в резюме выглядит сильнее строчки «магистрант».
