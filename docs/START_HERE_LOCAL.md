# NPR-GM: запуск на ноутбуке, 30.11.2026

**Сейчас нужен только этап 1.** Не устанавливать всё подряд, не покупать программы, не запускать обучение. Оригинальная игра может идти параллельно; не работать в её живом checkout. Зафиксированная версия проекта: f41daa85beb61dcc6937eb4970b91c05d70b74ba (332/332 tests; CI 46399540479, 46399540575, 46399704524 SUCCESS). Новый локальный комплект добавлен поверх неё.

## 1. Диагностика оборудования (без установки)
Windows: запустить tools/CHECK_PC.cmd, скопировать JSON из окна. Скрипт ничего не устанавливает, не отправляет данные и не пишет файлы; читает ОС, CPU, RAM, свободное место на диске расположения скрипта, GPU name/VRAM/driver и версии py/git, если доступны. Проверить вывод перед отправкой. Если скрипт не работает, открыть PowerShell и выполнить отдельно:
```powershell
nvidia-smi --query-gpu=name,memory.total,memory.free,driver_version --format=csv
py --version
git --version
```
Сообщить версию Windows, RAM, свободное место диска, на котором планируется установка; если команда отсутствует, сообщить это. Linux/macOS: те же nvidia-smi (если NVIDIA), python3 --version, git --version; df -h . (передать только число свободного места), ОС/CPU/RAM без имени хоста. Если Python уже есть, после клонирования выполнить python -m npr_gm.hardware; на Windows этот существующий probe может вернуть null для RAM, поэтому использовать системный результат. Не отправлять полный nvidia-smi -q, серийные номера, UUID, имя компьютера, домашние пути, IP, токены и архивы. Windows CMD подготовлен, на физическом Windows не проверен.

Ранее сообщались i7/32 GB/RTX 3060/8 GB VRAM; это не подтверждённое измерение. Реальная выделенная VRAM решает выбор backend/QLoRA. Не менять драйвер, не скачивать CUDA Toolkit и не ставить WSL до анализа.

## 2. Бесплатное окружение (после диагностики)
Официальные источники: https://www.python.org/downloads/ (Python 3.11), https://git-scm.com/downloads, https://github.com/ggml-org/llama.cpp/releases/tag/b12678, https://www.nvidia.com/Download/index.aspx (только если нужна смена драйвера). Необходимые компоненты только после определения OS/архитектуры. SQLite встроен в Python. VS Code необязателен. Для первого CPU/GPU inference желательно иметь свободно 10–15 GiB, для возможного обучения 25–40 GiB ориентировочно; не гарантия достаточности. Не скачивать 9B/полные HF веса сейчас.

В отдельной папке, НЕ внутри действующего NPR:
```sh
git clone https://github.com/sifiroth-gif/NPR-GM.git
cd NPR-GM
git checkout --detach f41daa85beb61dcc6937eb4970b91c05d70b74ba
python --version
python -m npr_gm.hardware
python -m unittest discover -s tests -v
python -m npr_gm.evaluate --check-data
```
На Windows, если python не найден, использовать py -3.11. Python 3.11 нужен для локального workflow. Ожидаемые 332 теста на указанной версии, не результаты ноутбука. Тесты не требуют GPU, секретов, игровых данных или pip-зависимостей. При ошибке остановиться и сообщить только код/краткий текст ошибки без частных путей.

## 3. Первый локальный запуск Qwen (после выбора runtime)
Подтверждённая конфигурация CI: llama.cpp b12678, Qwen3.5-4B-Q4_K_M.gguf, HF revision 8d43d974efc48399cb58957ad49c8b26bf5a109c, размер 3032091584 байт, SHA256 217002fa8008ef4fc6d548353a3aebef055a96e6ff8e0e2c0953ef8254a89c14.
Вес: https://huggingface.co/ggml-org/Qwen3.5-4B-GGUF/resolve/8d43d974efc48399cb58957ad49c8b26bf5a109c/Qwen3.5-4B-Q4_K_M.gguf
Бинарник выбирать по OS/CPU/GPU, не скачивать произвольный CUDA архив. В CI проверен Linux x64 CPU; Windows/CUDA на ноутбуке ещё не проверены. Контрольная сумма runtime для Linux CPU записана в .github/workflows/model-lab-pipeline.yml, не применять её к Windows архиву. Проверка веса: PowerShell Get-FileHash model.gguf -Algorithm SHA256, Linux sha256sum model.gguf. Несовпадение — остановиться.

Изолированное окружение после проверки Python: python -m venv .venv; Windows использовать .venv\Scripts\python.exe, Linux .venv/bin/python. Для точного токенизатора в CI использованы transformers==5.13.0 и jinja2==3.1.6 (транзитивные зависимости не зафиксированы полностью; локальная совместимость не подтверждена). Установка только для теста, не CUDA-training stack. Первый сервер: llama-server -m PATH_TO_GGUF --host 127.0.0.1 --port 8080 -c 4096 -np 1 -t 4 -ngl 0 --jinja. На Windows llama-server.exe из распакованного runtime. CPU baseline, GPU offload подобрать после замеров. Не открывать сервер в локальную сеть или интернет. В другом терминале из NPR-GM с тем же Python окружением: python -m npr_gm.lab_diagnostic --model Qwen3.5-4B-Q4_K_M. Это публичная синтетика, 2 хода, 4 вызова; не художественная оценка и не обучение. При необходимости остановить сервер Ctrl+C.

## 4. Локальная игровая память
Документ docs/LOCAL_MEMORY_REVIEW.md. Отдельная локальная изолированная копия NPR, не живая ветка. Код NPR pinned 3cb0fb1fdbadad44d632dc9adf16699fd239b2dd; проверить код-only smoke (python -m npr_gm.original_workflow_smoke --code-root PATH_TO_LOCAL_NPR_CODE). Снимок для частной разметки выбрать отдельно, с полными base/head SHA, синхронизированным NEXT/TURN на base и неизменным NEXT до head. Никаких записей в NPR. Манифесты/SQLite только в отдельном private_data вне обоих репозиториев. Plan → ручное review → dry-run → apply с approval. Это пока короткий непрерывный хвост (до 128 коммитов), не полная история 21 сессии. OOC исправления и amend не импортируются автоматически. Не отправлять содержимое памяти в этот чат/CI без отдельного решения.

## 5. Независимое испытание качества и обучение
docs/R4_PROTOCOL.md: сохранить оригинальный NPR-GM-R4-holdout-private-v1.zip, 18 кейсов/9 групп; исходный SHA256 набора ea8dba098ed705d72915d8cd69f9ca9716cd0c0ca3916eb215e6124663cac5b4. Это хэш набора, не утверждение о хэше ZIP. Если архив потерян, замена — новый отдельно зафиксированный holdout, не восстановление старого. Оценивать вслепую по ANNOTATION_GUIDE.md, не учить на eval/парафразах. Закрытые prompts/raw runs не публиковать. 0 approved SFT. После замеров и независимой проверки корпуса — отдельный ограниченный QLoRA smoke по docs/QLORA_PILOT.md. Не устанавливать тренировочный стек и не скачивать полные веса заранее. На телефоне пока только план, физические измерения Pixel 10 Pro XL отсутствуют. Мобильное приложение позже после проверки пригодности модели.

**Прислать сейчас:** только диагностический JSON (или ручные значения ОС, CPU, RAM, свободный диск, GPU, VRAM total/free, driver, версии Python/Git). Всё остальное — последовательные этапы, не обязательная установка сегодня.

30.11.2026 owner Windows baseline: Git 2.56.1.windows.1 and Python 3.12.3, isolated NPR-GM clone on D:, 332 tests in 96.410 s, 325 passed, 1 failure + 6 errors. Two tampered SQLite tests retained open sqlite3 connections (transaction context does not close) causing Windows cleanup WinError 32; five local workflow tests hit strict UTF-8 JSON decoder because test fixtures wrote non-ASCII using platform-default encoding. Fixed fixtures by explicit UTF-8 read/write and closing SQLite connections after transaction; no production validator weakening, no skips. Added Windows Python 3.12 CI with PYTHONUTF8=0 alongside existing Linux 3.11 checks. Windows and Linux CI PENDING; owner to git pull --ff-only and rerun full suite, then pinned Windows runtime selection and model test. Hardware directly observed: i7-10870H, 31.87 GiB RAM, RTX 3070 Laptop GPU 8192 MiB VRAM (7778 MiB free at measurement), driver 595.97, free disk C 22.7 GiB / D 126 GiB. Supersedes earlier RTX3060 claim; prefer D for model/cache. No actual local inference or training yet; no live game access. Raw log and local paths not stored.

30.11.2026 physical Windows retest confirmed by owner screenshot after fast-forward to 649d863f: 332/332 tests OK, 135.116 s, Python 3.12.3, Git 2.56.1.windows.1. Linux CI 46478201039 job 142058011682 SUCCESS; Windows hosted job 142058011999 FAILURE (9 original_workflow_private_path errors; different temp path environment). Hypothesis: Windows temp root lexical path differs from resolved path; canonicalize synthetic temp paths in test and smoke before strict _private checks. No change to production path safety. Follow-up CI PENDING. Owner's machine passed original suite. Official llama.cpp b12678 release assets selected Windows x64 CUDA 12.4: llama-b12678-bin-win-cuda-12.4-x64.zip sha256 bb6cda142f1178883af49a8ba7ecb95d5f90ce06d24364a146aa137b6e64069d; cudart-llama-bin-win-cuda-12.4-x64.zip sha256 8c79a9b226de4b3cacfd1f83d24f962d0773be79f1e7b75c6af4ded7e32ae1d6. User next downloads and verifies these plus pinned GGUF (existing SHA), checks llama-server.exe --version and --list-devices. Install on D, no CUDA toolkit, no driver change, no training or live game writes. Windows CUDA inference not yet measured.
