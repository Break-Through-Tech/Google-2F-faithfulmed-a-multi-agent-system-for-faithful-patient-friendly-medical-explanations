"""Install NLTK's pronunciation corpus from the local cmudict wheel, without a fetch."""

from pathlib import Path


def main():
    import cmudict
    import nltk
    try:
        nltk.corpus.cmudict.dict()
        print('Existing NLTK pronunciation corpus retained.')
        return
    except LookupError:
        pass
    destination = Path(nltk.data.path[0]) / 'corpora' / 'cmudict'
    destination.mkdir(parents=True, exist_ok=True)
    entries = cmudict.entries()
    with (destination / 'cmudict').open('w', encoding='utf-8') as stream:
        for word, phones in entries:
            stream.write(f"{word.upper()} 1 {' '.join(phones)}\n")
    # NLTK uses the corpus subdirectory path and the `cmudict` filename.
    print(f'Prepared {len(entries)} pronunciation entries at {destination}.')


if __name__ == '__main__':
    main()
