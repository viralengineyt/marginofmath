from engine.renderer.caption_numbers import merge_number_words


def _merge(text):
    words = [{'word': w, 'start': float(i), 'end': i + 0.5} for i, w in enumerate(text.split())]
    return merge_number_words(words)


def test_spelled_amounts_read_as_digits():
    got = _merge('Max spends one hundred sixty dollars, then twenty-two workdays and two habits.')
    assert [w['word'] for w in got] == ['Max', 'spends', '$160,', 'then', '22', 'workdays', 'and', 'two', 'habits.']
    assert got[2]['start'] == 2.0 and got[2]['end'] == 5.5


def test_thousands_percent_cents_and_minus():
    words = [w['word'] for w in _merge('Ben has one thousand nine hundred ten dollars, 4.5 and four point five '
                                       'percent, one dollar fifty, minus one hundred dollars.')]
    assert '$1,910,' in words and '4.5%,' in words and '$1.50,' in words and '-$100.' in words


def test_digits_pass_through_unchanged():
    text = 'Ava ends at $40, Kai at $112.'
    assert [w['word'] for w in _merge(text)] == text.split()


def test_hyphenated_measures():
    assert [w['word'] for w in _merge('a four-hundred-gram bag, the three-hundred-gram one.')] == \
        ['a', '400 g', 'bag,', 'the', '300 g', 'one.']
