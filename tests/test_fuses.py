import pytest

from calc.errors import CalcError
from calc.modes.fuses import FusesMode
from calc.modes.fuses.data import FAMILIES, FUSE_TYPES, estimate_current, find_family, heating_coefficient
from calc.settings import Settings
from calc.style import strip_ansi


@pytest.fixture
def fuses() -> FusesMode:
    return FusesMode(Settings())


def text(mode: FusesMode, line: str) -> str:
    output = mode.evaluate(line)
    assert output is not None
    return strip_ansi(output.text)


def copied(mode: FusesMode, line: str) -> str | None:
    output = mode.evaluate(line)
    assert output is not None
    return output.copy


# ----------------------------------------------------------------------------------------------
# The data
# ----------------------------------------------------------------------------------------------


def test_every_family_is_complete() -> None:
    assert len(FUSE_TYPES) == len(set(FUSE_TYPES))
    for family in FAMILIES:
        assert family.source and family.title
        assert list(family.ratings) == sorted(family.ratings)
        for rating, fuse in family.ratings.items():
            assert fuse.cold_mohm > 0
            if fuse.drop_mv is not None:
                # warmed up at its rating, a fuse's resistance is at least its cold resistance
                assert fuse.drop_mv / rating >= fuse.cold_mohm * 0.999, (family.name, rating)


def test_figures_match_the_datasheets() -> None:
    """Spot checks against the published tables (see the sources in data.py)."""
    standard = find_family('standard')
    mini = find_family('mini')
    glass = find_family('glass')
    jcase = find_family('jcase')
    assert standard and mini and glass and jcase
    assert (standard.ratings[10].cold_mohm, standard.ratings[10].drop_mv) == (7.70, 109)
    assert (mini.ratings[10].cold_mohm, mini.ratings[10].drop_mv) == (7.42, 108)
    assert (jcase.ratings[20].cold_mohm, jcase.ratings[20].drop_mv) == (4.29, 106)
    assert (glass.ratings[1].cold_mohm, glass.ratings[1].drop_mv) == (190, 310)
    assert glass.ratings[40].cold_mohm == 1.9  # Bussmann really does list 40 A above 35 A


def test_blade_resistance_falls_as_the_rating_rises() -> None:
    for family in FAMILIES:
        if family.name == 'glass':
            continue  # see test_figures_match_the_datasheets
        figures = [fuse.cold_mohm for fuse in family.ratings.values()]
        assert figures == sorted(figures, reverse=True), family.name


def test_aliases() -> None:
    assert find_family('ATO') is find_family('standard')
    assert find_family('micro') is find_family('micro2')
    assert find_family('agc') is find_family('glass')
    assert find_family('nope') is None


# ----------------------------------------------------------------------------------------------
# The estimate
# ----------------------------------------------------------------------------------------------


def test_small_currents_use_the_cold_resistance() -> None:
    mini = find_family('mini')
    assert mini
    fuse = mini.ratings[10]
    assert estimate_current(fuse, 10, 0.5) == pytest.approx(0.5 / 7.42, rel=1e-4)
    assert estimate_current(fuse, 10, 0) == 0


def test_the_rated_current_gives_the_datasheet_voltage_drop() -> None:
    for family in FAMILIES:
        for rating, fuse in family.ratings.items():
            if fuse.drop_mv is not None:
                assert estimate_current(fuse, rating, fuse.drop_mv) == pytest.approx(rating, rel=1e-9)


def test_heating_lowers_the_estimate_near_the_rating() -> None:
    standard = find_family('standard')
    assert standard
    fuse = standard.ratings[10]
    cold_only = 100 / 7.70  # 13 A: what a cold-resistance chart says for a 100 mV drop
    assert estimate_current(fuse, 10, 100) == pytest.approx(9.53, abs=0.01)
    assert estimate_current(fuse, 10, 100) < cold_only


def test_no_published_drop_means_constant_resistance() -> None:
    glass = find_family('glass')
    assert glass
    assert heating_coefficient(glass.ratings[35], 35) == 0
    assert estimate_current(glass.ratings[35], 35, 14) == pytest.approx(10)


# ----------------------------------------------------------------------------------------------
# The mode
# ----------------------------------------------------------------------------------------------


def test_a_fuse_type_is_needed_first(fuses: FusesMode) -> None:
    with pytest.raises(CalcError, match='Choose a fuse type first'):
        fuses.evaluate('10 5')


def test_selecting_a_type_lists_its_ratings(fuses: FusesMode) -> None:
    assert text(fuses, 'mini') == (
        'Fuse type is now mini (MINI / ATM blade)\n'
        'Amp ratings for mini fuses:  2 A   3 A   4 A   5 A   7.5 A   10 A   15 A   20 A   25 A   30 A '
    )
    assert fuses.fuse_type == 'mini'
    assert 'Fuse type is now' not in text(fuses, 'mini')  # unchanged, so not announced again


def test_aliases_select_the_family(fuses: FusesMode) -> None:
    assert 'Fuse type is now standard' in text(fuses, 'ato')
    assert fuses.prompt == 'fuses:standard >>> '


@pytest.mark.parametrize('line', ['mini 10 5', 'MINI 10A 5mV', 'mini 10 a 5 mv', 'mini 10a5mv', 'mini  10   5'])
def test_reading_formats(fuses: FusesMode, line: str) -> None:
    assert text(fuses, line).endswith('Current drawn by a  10 A  mini fuse dropping 5 mV is roughly 672.9 mA')


def test_the_last_type_is_reused(fuses: FusesMode) -> None:
    fuses.evaluate('standard')
    assert 'standard fuse' in text(fuses, '7.5 12')
    assert copied(fuses, '7.5 12') == '1.1 A'


def test_currents_over_the_rating_are_flagged(fuses: FusesMode) -> None:
    assert "more than the fuse's 10 A rating" in text(fuses, 'mini 10 150')
    assert 'more than' not in text(fuses, 'mini 10 100')


def test_overloads_get_a_range_rather_than_the_saturating_estimate(fuses: FusesMode) -> None:
    # the model levels off at 1.29x the rating for a 10 A glass fuse; past the rated drop a range is given
    fuse = find_family('standard')
    assert fuse is not None and fuse.ratings[10].drop_mv is not None
    drop = fuse.ratings[10].drop_mv
    output = fuses.evaluate(f'standard 10 {drop * 10:g}')
    assert output is not None
    assert 'between 10.0 A and 100.0 A' in strip_ansi(output.text)
    assert output.copy == '10.0 A to 100.0 A'
    output = fuses.evaluate(f'standard 10 {drop:g}')  # exactly the rated drop: the model still holds
    assert output is not None and output.copy == '10.0 A'


def test_missing_voltage_drop_is_flagged_when_it_matters(fuses: FusesMode) -> None:
    assert 'heating is not accounted for: the real current is probably lower' in text(fuses, 'glass 35 20')
    assert 'not accounted for' not in text(fuses, 'glass 35 1')  # 0.7 A: heating doesn't matter yet
    assert 'not accounted for' not in text(fuses, 'glass 30 200')  # has a published drop


@pytest.mark.parametrize(
    ('line', 'message'),
    [
        ('mini 10 5 garbage', 'Expected'),
        ('mini 11 5', 'There is no 11 A mini fuse'),
        ('minii 10 5', 'Unknown fuse type "minii"'),
        ('mini ten five', 'Expected'),
        ('jcase 80 5', 'There is no 80 A jcase fuse'),  # not a Littelfuse JCASE rating
    ],
)
def test_bad_input(fuses: FusesMode, line: str, message: str) -> None:
    with pytest.raises(CalcError, match=message):
        fuses.evaluate(line)


def test_help_lists_every_family_and_its_source(fuses: FusesMode) -> None:
    help_text = strip_ansi('\n'.join(fuses.help_lines()))
    for family in FAMILIES:
        assert f'"{family.name}"' in help_text
        assert family.source in help_text


def test_completion(fuses: FusesMode) -> None:
    assert [s.text for s in fuses.suggestions('mi', explicit=False)] == ['mini', 'micro2', 'micro3']
    assert [s.text for s in fuses.suggestions('maxi ', explicit=False)][:3] == ['20', '25', '30']
    assert [s.text for s in fuses.suggestions('maxi 3', explicit=False)] == ['30', '35']
    assert fuses.suggestions('maxi 30 ', explicit=False) == []
    assert fuses.suggestions('', explicit=False) == []
