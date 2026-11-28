// SPDX-License-Identifier: GPL-3.0-or-later

use crate::intent::Percent;

/// Why a complete level slot could not be converted to a percent.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum NumberError {
    Invalid,
    OutOfRange,
}

/// Parse one level slot. Bare values use percentage points. A fraction
/// written as "half" or "a half" means 50 percent.
pub fn parse_percent(text: &str) -> Result<Percent, NumberError> {
    let text = text.trim();
    let text = if let Some(number) = text.strip_suffix('%') {
        number.trim_end()
    } else if let Some((number, unit)) = text.rsplit_once(char::is_whitespace) {
        if unit.eq_ignore_ascii_case("percent") {
            number.trim_end()
        } else {
            text
        }
    } else {
        text
    };

    let value = if text
        .bytes()
        .all(|ch| ch.is_ascii_digit() || b"+-.".contains(&ch))
    {
        text.parse::<f64>().ok()
    } else {
        spoken(text)
    }
    .ok_or(NumberError::Invalid)?;
    Percent::try_from(value).map_err(|_| NumberError::OutOfRange)
}

fn spoken(text: &str) -> Option<f64> {
    let text = text.to_ascii_lowercase();
    let mut words = Vec::new();
    for word in text.split_whitespace() {
        if let Some((ten, unit)) = word.split_once('-') {
            if !TENS.contains(&ten) || one_to_nine(unit).is_none() {
                return None;
            }
            words.extend([ten, unit]);
        } else {
            words.push(word);
        }
    }
    // The English sign applies to the whole spoken number.
    match words.as_slice() {
        ["minus" | "negative", rest @ ..] => unsigned_spoken(rest).map(|value| -f64::from(value)),
        _ => unsigned_spoken(&words).map(f64::from),
    }
}

fn unsigned_spoken(words: &[&str]) -> Option<u16> {
    match words {
        ["half"] | ["a", "half"] => Some(50),
        [unit, "hundred", rest @ ..] => {
            let hundreds = one_to_nine(unit)? * 100;
            let tail = match rest {
                [] => 0,
                ["and", rest @ ..] => below_hundred(rest)?,
                _ => below_hundred(rest)?,
            };
            Some(hundreds + tail)
        }
        _ => below_hundred(words),
    }
}

const SMALL: [&str; 20] = [
    "zero",
    "one",
    "two",
    "three",
    "four",
    "five",
    "six",
    "seven",
    "eight",
    "nine",
    "ten",
    "eleven",
    "twelve",
    "thirteen",
    "fourteen",
    "fifteen",
    "sixteen",
    "seventeen",
    "eighteen",
    "nineteen",
];
const TENS: [&str; 8] = [
    "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety",
];

fn one_to_nine(word: &str) -> Option<u16> {
    SMALL[1..10]
        .iter()
        .position(|name| *name == word)
        .map(|i| i as u16 + 1)
}

fn below_hundred(words: &[&str]) -> Option<u16> {
    let tens = |word: &str| {
        TENS.iter()
            .position(|name| *name == word)
            .map(|i| (i as u16 + 2) * 10)
    };
    match words {
        [word] => SMALL
            .iter()
            .position(|name| name == word)
            .map(|i| i as u16)
            .or_else(|| tens(word)),
        [ten, unit] => Some(tens(ten)? + one_to_nine(unit)?),
        _ => None,
    }
}

#[cfg(test)]
mod tests {
    use super::{NumberError, parse_percent};

    #[test]
    fn parses_numeric_and_spoken_levels() {
        for (text, expected) in [
            ("0", 0.0),
            (" 57.5 % ", 57.5),
            ("50 PERCENT", 50.0),
            ("seventeen", 17.0),
            ("Seventy-five percent", 75.0),
            ("one hundred", 100.0),
            ("half", 50.0),
            ("a half", 50.0),
        ] {
            assert_eq!(parse_percent(text).unwrap().get(), expected, "{text}");
        }
    }

    #[test]
    fn distinguishes_invalid_and_out_of_range_levels() {
        for text in ["150%", "-20", "minus twenty", "one hundred and five"] {
            assert_eq!(parse_percent(text), Err(NumberError::OutOfRange), "{text}");
        }
        for text in [
            "",
            "NaN",
            "inf",
            "1e2",
            "5 or 10",
            "twenty percent now",
            "fifty ten",
            "-twenty",
            "seventy--five",
        ] {
            assert_eq!(parse_percent(text), Err(NumberError::Invalid), "{text}");
        }
    }
}
