from app import (STAGE_LABELS, LogStream, render_percent_from_line,
                 stage_index_from_line, validate_inputs)


def test_stage_index_from_line():
    assert stage_index_from_line("18:20:00 INFO [3/6] Отделение вокала") == 2
    assert stage_index_from_line("[1/6] Аудио: поиск или скачивание") == 0
    assert stage_index_from_line("[6/6] Сборка видео (MoviePy)") == 5
    assert stage_index_from_line("[7/6] нет такого этапа") is None
    assert stage_index_from_line("[0/6] нет такого этапа") is None
    assert stage_index_from_line("просто строка") is None


def test_render_percent_from_line():
    assert render_percent_from_line("frame_index:  45%|####") == 45
    assert render_percent_from_line("frame_index: 100%|#########| 240/240") == 100
    assert render_percent_from_line("chunk:  23%|##3") is None
    assert render_percent_from_line("frame_index: 200%") is None
    assert render_percent_from_line("обычная строка") is None


def test_validate_inputs():
    assert validate_inputs("") == "Введите название песни."
    assert validate_inputs("   ") == "Введите название песни."
    assert validate_inputs("Кино - Группа крови") is None


def test_stage_labels():
    assert len(STAGE_LABELS) == 6
    assert STAGE_LABELS[0] == "Аудио"
    assert STAGE_LABELS[-1] == "Видео"


def test_log_stream_splits_lines():
    lines = []
    stream = LogStream(on_line=lines.append)
    assert stream.write("первая\nвто") == len("первая\nвто")
    assert lines == ["первая"]
    stream.write("рая\n\n   \nтретья\n")
    assert lines == ["первая", "вторая", "третья"]


def test_log_stream_filters_progress_noise():
    lines, percents = [], []
    stream = LogStream(on_line=lines.append, on_percent=percents.append)
    stream.write("\rframe_index:   0%|          | 0/240 [00:00<?, ?it/s]")
    stream.write("\rframe_index:  55%|#####5    | 132/240 [00:14<00:11,  9.0it/s]\r")
    stream.write("chunk:  23%|##3       | 41/177 [00:00<00:00, 383.32it/s]\n")
    stream.write("Adjustment: 100%|##########| 189.18/189.18\n")
    stream.write("MoviePy - Done !\n")
    assert percents == [0, 55]
    assert lines == ["MoviePy - Done !"]


def test_log_stream_strips_log_timestamps():
    lines = []
    stream = LogStream(on_line=lines.append)
    stream.write("12:34:56 INFO    [1/6] Аудио: поиск или скачивание\n")
    stream.write("12:34:57 WARNING Низкая уверенность\n")
    assert lines == ["[1/6] Аудио: поиск или скачивание", "Низкая уверенность"]


def test_log_stream_flushes_tail():
    lines = []
    stream = LogStream(on_line=lines.append)
    stream.write("хвост без перевода строки")
    assert lines == []
    stream.flush()
    assert lines == ["хвост без перевода строки"]
    stream.flush()
    assert lines == ["хвост без перевода строки"]
    assert stream.isatty() is False
    assert stream.encoding == "utf-8"
