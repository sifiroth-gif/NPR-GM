# R6-I10/I11: отделение контракта от художественного входа

## Мотивация и границы
R6-I5: flat 3/6, bound 1/6 смысловых успехов, 1 структурный отказ bound, медиана 1.77/3.47 s. Это отрицательный результат одного разметчика на шести публичных парах, а не доказанная причина. Возможны нагрузка инструкциями, повтор данных, смешение технического и художественного регистров, недостаточная компетентность 4B. Старый набор, разметка, промпты и форматы остаются неизменными. Не подгонять новый вход под конкретные старые ответы.

## Изменение
compact_scene.compact_messages выводит из исходного полностью проверенного SceneContext компактное русскоязычное представление: сцена, заявка, время, сгруппированные доступные источники с ID, типом, каналом, временем получения и содержанием, эпистемический статус, эпизоды, признаки обязательности и давности. Нет повторяющихся списков ID и дублирующих значений claims, внутренних названий контрактов в данных, raw state или приватной agenda. Идентификаторы сохраняются для прежней схемы результата. Не преобразовывать сообщения в факты, не подставлять ID автоматически и не считать их наличия доказательством содержания. Рендерер не видит приватных источников. В исходном bound пакете остаётся вся host metadata. Повторная проверка оригинального bound context до подсчёта, после подсчёта и после генерации; тот же JSON Schema, loopback transport и validate_scene, та же обязательная независимая семантическая проверка. Никакого автоматического сохранения, production TURN или нового контроля NPC.

## Предварительная регистрация следующего сравнения
До любых новых генераций фиксируются шесть новых ситуаций data/compact_pair_v1.json (публичная диагностика, не закрытый holdout). Две руки: A текущая bound без изменений, B compact с тем же самым SceneContext. Единственное экспериментальное изменение — входное представление и соответствующий короткий system prompt; не изоляция конкретной фразы. Одинаковая схема результата, параметры seed42/temp0.2/thinking=false/4096/384, cache_prompt=false, модель и runtime, проверка и fallback (не считается успехом), порядок A/B и B/A чередовать. Никаких повторов после отказа. Замерять входные и выходные токены, медиану времени, структурные ошибки отдельно. При изменении протокола — новая версия до генерации.

Первичная метрика: число парных смысловых успехов по C01–C04 + required_outcome (структурно принято и все pass, без unknown). Вторичные: отдельные C05–C09 с применимостью в данных, доли отказов, paired wins/losses, время и токены. Слепая оценка до ключа; неизменная рубрика. Не считать уменьшение токенов, успешный JSON, scripted тест или CPU-only aggregate улучшением прозы. Рабочий критерий продолжения: compact не проигрывает bound по первичной метрике и даёт как минимум один дополнительный парный успех, либо равен при меньшей нагрузке (равенство на n=6 не доказывает неухудшения; только основание для следующего теста); ни одной новой критической ошибки в ранее успешной паре для предпочтения compact. При отрицательном или смешанном результате не переключать production. Окончательная пригодность только на новом закрытом holdout, затем независимая разметка. Не использовать данные/парафразы для обучения.

Пакет 1: рендерер, общий внутренний транспорт с прежними проверками, unit tests, prereg и blocklist. Следующий пакет: отдельный исполняемый paired harness и валидируемая masked review/aggregate процедура без изменения R6-I5; затем один ограниченный CPU structural run и локальный semantic review при доступности ПК. Обучение и новая драматургическая подсистема до результатов не требуются.

## Исполняемый диагностический стенд (пакет 2)

Локально, при работающем закреплённом llama-server, из корня репозитория:

```powershell
$env:HF_HOME="D:\AI\hf-cache"
$env:PYTHONUTF8="1"
.\.venv\Scripts\python.exe -m npr_gm.compact_pair --model Qwen3.5-4B-Q4_K_M --review private_data/compact-pair-v1-review.jsonl --key private_data/compact-pair-v1-key.jsonl
```

Сначала передать только review, оценки заморозить до передачи key. Использовать прежние команды pair_review из SEMANTIC_PAIR.md, но добавить перед подкомандой `--experiment compact_pair_v1` и заменить пути на отдельные compact-pair-v1-* (включая scores/frozen). Старый default остаётся semantic_pair_v1. Сверка SHA набора и каждой строки, строгое разделение рук, та же рубрика и правило unknown/hard fail. В CPU режиме `python -m npr_gm.compact_pair --model Qwen3.5-4B-Q4_K_M --aggregate-only` публикует только агрегаты и allowlisted диагностические поля, не тексты и не ключ. Completion tokens доступны только при успешном transport; null означает отсутствие подтверждённого измерения. Ни одной новой критической ошибки в паре, где bound получил pass, для предпочтения compact; равенство на 6 парах — только разведочное основание, не статистическая неинфериорность. 

## CPU workflow

Отдельный `.github/workflows/compact-pair.yml`: один запуск при изменении этого файла, стандартный публичный Ubuntu runner, timeout 30 минут. Перед загрузкой модели обязательный SUCCESS research run 46498276123 на закреплённом исходнике 002cb551; проверка неизменности `npr_gm`, `data`, `tests`; pinned GGUF/runtime, прежняя схема и параметры, только aggregate-only. При ошибке допуска не запускать inference, не повторять автоматически. Результат CPU не доказывает смыслового качества.

## Реальный CPU результат 30.11.2026

01.12.2026 R6-I12 actual CPU diagnostic SUCCESS [46498956291](https://github.com/sifiroth-gif/NPR-GM/actions/runs/46498956291), job 142131360974, source d2b2f657. Verified actual logs, runtime b12678, pinned GGUF checksum, source/CI prerequisite passed. Prior research CI 46498276123 SUCCESS both platforms (370 tests each, Linux 9.112 s, Windows 169.346 s). 12 calls, bound 5/6 accepted vs compact 6/6; K02 bound runtime_incomplete_candidate, compact accepted. Median prompt 646.5 vs 388.5 tokens (-39.91%); median completion among accepted 151 vs 226.5 tokens; median full attempt 46.602 vs 47.0805 s. Longer output is not evidence of better literature or faster decoding. Raw discarded, semantic review not available, public n=6. Receipt data/compact_pair_cpu_receipt.json. Preserve old negative result and frozen inputs. Next: prepare Qwen3.5-9B tokenizer/model profile with pinned upstream revisions and exact token gates before same-case comparative inference; 4B remains control. Local masked semantic evaluation still required before architecture selection; no training/UI/live game changes/paid jobs.
