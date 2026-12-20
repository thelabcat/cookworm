# !/usr/bin/env python3
"""Cookworm Utils

Tools for loading, editing, and saving the wordlist and popdefs of
BookWorm Deluxe.


The rules for unpacking the dictionary are simple:

    1. Read the number at the start of the line, and copy that many characters
    from the beginning of the previous word. (If there is no number, copy as
    many characters as you did last time.)

    2. Append the following letters to the word.

As for the popdefs format, each line is: "WORD\t(part of speech abbreviation)
definiton; another definition"

Copyright 2026 Wilbur Jaywright d.b.a. Marswide BGL.

Licensed under the Apache License, Version 2.0 (the "License");
you may not use this file except in compliance with the License.
You may obtain a copy of the License at

    http://www.apache.org/licenses/LICENSE-2.0

Unless required by applicable law or agreed to in writing, software
distributed under the License is distributed on an "AS IS" BASIS,
WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
See the License for the specific language governing permissions and
limitations under the License.

S.D.G.
"""

import bisect
import logging
import os.path as op
from pathlib import Path
import platform
import sys
import warnings
import nltk
from nltk.corpus import wordnet
from wordfreq import zipf_frequency

# Language and charset information
DOS_LINE_ENDING = "\r\n"
"""Line ending used by MS-DOS and by extension BookWorm"""

FILE_ENC = "iso 8859-15"
"""File encoding used by BookWorm"""

# Make sure we have the NLTK wordnet for our English dictionary
# Note: Without internet, nltk.download will quietly fail and return False.
# With internet, it will return True even if we already had wordnet.
# Only print info if we fail to connect
# The bundled Linux executable does not try: on other distros its Python can
# fail to verify TLS certificates (see issue #18), so the download would fail.
# It carries a copy of wordnet inside, which can't be updated.
if sys.platform.startswith("linux") and getattr(sys, "frozen", False):
    logging.getLogger(__name__).debug(
        "Frozen Linux executable: not downloading NLTK wordnet, using the bundled copy"
        )
else:
    nltk.download("wordnet", quiet=True)
try:
    WORD_POS = {
        wordnet.NOUN: "n.",
        wordnet.VERB: "v.",
        wordnet.ADJ: "adj.",
        wordnet.ADJ_SAT: "adj.",
        wordnet.ADV: "adv.",
        # "Interjection": "int.",
        # "Preposition": "prep.",
        # "Conjugation": "conj."
    }
    """Word part-of-speech's that NLTK wordnet may return, and their abbreviations to use for in-game definitions."""

    HAVE_WORDNET = True
    """Wordnet NLTK was successfully imported? (yes)"""

# Referencing word part-of-speech's in wordnet when we don't have wordnet
# raises a LookupError.
except LookupError:
    warnings.warn("NLTK wordnet load failed with LookupError.")
    print("Auto definition will not be available.")
    WORD_POS = None
    """Would be word part-of-speech's that NLTK wordnet could return, but wordnet did not import"""

    HAVE_WORDNET = False
    """WordNet NLTK was successfully imported? (no)"""

LANG = "en"
"""Language to use when checking word rarity"""

RARE_THRESH = 3.5
"""Words with usage less than this should probably get definitions"""

# BookWorm Deluxe's internal word length delimiters
WORD_LENGTH_MIN = 3
"""BookWorm won't allow moves less than three characters"""

WORD_LENGTH_MAX = 12
"""BookWorm can't handle moves longer than 12 tiles"""

_GAME_PATH_C_DEFAULT = Path("Program Files", "PopCap Games", "BookWorm Deluxe")
"""Default game path inside the Microsoft C drive"""

_GAME_PATH_C_X86_DEFAULT = Path(
    "Program Files (x86)", "PopCap Games", "BookWorm Deluxe"
)
"""32-bit default game path inside the Microsoft C drive"""

GAME_PATH_NIX_DEFAULT = (
    Path("~", ".wine", "drive_c").expanduser().joinpath(_GAME_PATH_C_DEFAULT)
)
"""Default game path for a *NIX platform"""

GAME_PATH_OS_DEFAULT = {
    "Linux": GAME_PATH_NIX_DEFAULT,
    "Darwin": GAME_PATH_NIX_DEFAULT,
    "Windows": op.join("C:\\", _GAME_PATH_C_DEFAULT),
}[platform.system()]
"""Default game path, automatically based on the OS"""

TEXT_FILETYPE = [("Plain text", ".txt")]
"""Tkinter file dialog types filter for plain text files"""

# Names of the two game files we can edit
WORDLIST_FILE = "wordlist.txt"
"""File name of the entire list of words that BookWorm Deluxe knows"""

POPDEFS_FILE = "popdefs.txt"
"""File name of the pop-up definitions that BookWorm Deluxe shows when it has one"""


def nix_wine_game_paths() -> tuple[Path, Path]:
    """Wine BookWorm folders for the current HOME, 32-bit first then 64-bit."""
    drive_c = Path("~", ".wine", "drive_c").expanduser()
    return (
        drive_c.joinpath(_GAME_PATH_C_X86_DEFAULT),
        drive_c.joinpath(_GAME_PATH_C_DEFAULT),
    )


def resolve_os_default_game_path() -> Path:
    """Pick the Wine BookWorm folder that exists, or the historical default.

    On Windows this is GAME_PATH_OS_DEFAULT. On Linux and Darwin, a valid
    Program Files (x86) install wins, then a valid Program Files install,
    then whichever of those folders exists, then Program Files.
    """
    if platform.system() not in ("Linux", "Darwin"):
        return Path(GAME_PATH_OS_DEFAULT)

    existing = None
    for candidate in nix_wine_game_paths():
        if is_game_path_valid(str(candidate)):
            return candidate
        if existing is None and candidate.exists():
            existing = candidate
    if existing is not None:
        return existing
    return nix_wine_game_paths()[1]


def is_game_path_valid(path: str) -> bool:
    """Check if the wordlist and popdefs files exist at the given path

    Args:
        path (str): A complete path to a folder, allegedly the game's.

    Returns:
        valid (bool): If we found the two files."""

    return op.exists(op.join(path, WORDLIST_FILE)) and op.exists(
        op.join(path, POPDEFS_FILE)
    )


def unpack_wordlist(wordlist: str) -> list:
    """Unpack the game's wordlist syntax

    Args:
        wordlist (str): The contents of wordlist.txt

    Returns:
        words (list): The parsed word list"""

    words = []
    copy = 0  # Number of characters to copy from previous word
    for listing in wordlist.strip().splitlines():
        # Skip any blank listings
        if not listing:
            continue

        # Parse any numbers at the beginning of the listing as the copy count
        i = 0  # Ensure the variable exists.
        for i, char in enumerate(listing):
            if not char.isnumeric():
                break  # i is now the index of the first letter in the listing

        # Set copystr to any digits at the beginning of the listing
        copystr = listing[:i]

        if copystr:  # If there is a new copy count, don't reuse the last one
            copy = int(copystr)

        # Copy from the last word, and add the letters from the listing?
        if words:
            words.append(words[-1][:copy] + listing[i:])

        # Do not copy from the last word, but trim off a zero copy count?
        elif not copy:
            words.append(listing[i:])

        else:
            raise ValueError(
                "Copy count is {copy} at the first word: Nothing to copy from."
            )

    return words


def pack_wordlist(words: list[str]) -> str:
    """Pack to the game's wordlist syntax

    Args:
        words (list[str]): A list of words

    Returns:
        wordlist (str): The contents of a new wordlist.txt"""

    # Each packed word listing in the new file
    listings = []

    # The number of letters copied to the word before the current one
    oldcopy = 0

    for i, new_word in enumerate(words):
        # The first word cannot possibly copy anything: Should be listed whole
        if i == 0:
            listings.append(new_word)
            old_word = new_word
            continue

        # copy = number of leading letters shared with the previous word
        copy = len(op.commonprefix((old_word, new_word)))

        # Only include the copy count in the listing if it has changed,
        # and only include the differing letters of the new word.
        listings.append(str(copy) * (copy != oldcopy) + new_word[copy:])
        oldcopy = copy
        old_word = new_word

    # The original files ended with a blank line
    return DOS_LINE_ENDING.join(listings) + DOS_LINE_ENDING


def unpack_popdefs(popdefs: str) -> dict[str, str]:
    """Unpack the game's popdefs syntax to a dictionary

    Args:
        popdefs (str): The contents of popdefs.txt

    Returns:
        definitions (dict[str, str]): The parsed popup definitions."""

    # Split all non-blank lines at a tab, into the word and its definition.
    # The popdefs list capitalizes words, so lowercase them.
    return {
        line.split("\t")[0].lower(): line.split("\t")[1]
        for line in popdefs.strip().splitlines()
        if line
    }


def pack_popdefs(defs: dict[str, str]) -> str:
    """Pack a dictionary into the game's popdefs syntax

    Args:
        defs (dict[str, str]): Dictionary of word: meaning pairs.

    Returns:
        popdefs (str): The contents of a new popdefs.txt"""

    return (
        DOS_LINE_ENDING.join(
            [word.upper() + "\t" + definition for word, definition in defs.items()]
        )
        + DOS_LINE_ENDING
    )  # The original files ended with a blank line


def build_auto_def(word: str) -> str | None:
    """Construct a definition line for a word automatically

    Args:
        word (str): The word to define

    Returns:
        result (str): Either a definition for the game to use,
            or an error message upon faliure.
        success (bool): Wether or not we succeeded."""

    if not HAVE_WORDNET:
        return (
            "We need to download NLTK wordnet for this. "
            + "Please connect to the internet, then restart the application.",
            False,
        )

    try:
        synsets = wordnet.synsets(word)
    except LookupError:
        return "LookupError raised. " + "The NLTK wordnet package is missing.", False

    if not synsets:
        return f"No definition found for '{word}'.", False

    # Group definitions together by word part-of-speech
    pos_groups = {}
    for ss in synsets:
        pos_groups.setdefault(ss.pos(), []).append(ss.definition())

    return (
        "; ".join(  # type groups are split by semicolon
            f"({WORD_POS[pos]}) " +  # Each type group starts with the type
            # Definitions within a group are also split by semicolon
            # Each definition should also be capitalized
            "; ".join((d.capitalize() for d in definitions))
            # Iterate through type groups with the definitions in them
            for pos, definitions in pos_groups.items()
            # The last definition needs a period.
        )
        + ".",
        True,
    )  # Report success


def get_word_usage(word: str) -> float:
    """Get how often a word is used.

    Args:
        word (str): The word to check.

    Returns:
        usage (float): A number ranging from 0 to 8.
            0 means we had no usage listed.
            1 is the minimum registered usage."""

    return zipf_frequency(word, LANG)


def binary_search(elements, value) -> int | None:
    """A binary search implementation.
        By Bartosz Zaczyński on <https://realpython.com/>

    Args:
        elements (iter): The sorted iterable to search through
        value (object): The value to get the index of

    Returns:
        result (int|None): The index, or NoneType if not found
    """

    index = bisect.bisect_left(elements, value)
    if index < len(elements) and elements[index] == value:
        return index

    # Lookup failed
    return None


def deepest_valid_path(path: str | Path) -> Path:
    """Find the deepest part of the given path that is valid

    Args:
        path (str | Path): The path to test.

    Returns:
        valid (Path): The closest we could really get to the specified path."""

    path = Path(path).absolute()
    while not path.exists():
        path = path.parent

    return path


def is_len_valid(word: str) -> bool:
    """Check if a word's length is valid.

    Args:
        word (str): The word to check.

    Returns:
        result (bool): Is the word of valud length?"""

    return WORD_LENGTH_MIN <= len(word) <= WORD_LENGTH_MAX
