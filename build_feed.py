#!/usr/bin/env python3
"""Flux quotidien NovaIPTV : classements TMDB, notes OMDb (Rotten Tomatoes, IMDb, Metacritic)
et images de fond HD, calculés une fois par jour pour toutes les applis.

Clés lues dans l'environnement (secrets GitHub) : TMDB_KEY, OMDB_KEY.
Écrit feed/v1.json (lu par les applis) et state/*.json (caches entre deux passages).
Aucune donnée d'utilisateur n'est lue ni écrite ici.
"""
import datetime as dt
import json
import os
import sys
import time
import urllib.parse
import urllib.request

TMDB_KEY = os.environ.get('TMDB_KEY', '').strip()
OMDB_KEY = os.environ.get('OMDB_KEY', '').strip()
ROOT = os.path.dirname(os.path.abspath(__file__))
STATE = os.path.join(ROOT, 'state')
FEED = os.path.join(ROOT, 'feed')
OMDB_BUDGET = int(os.environ.get('OMDB_BUDGET', '950'))      # quota gratuit : 1 000 / jour
BACKDROP_BUDGET = int(os.environ.get('BACKDROP_BUDGET', '3500'))
REFRESH_DAYS = 30
NOW = int(time.time())
YEAR = dt.datetime.now(dt.timezone.utc).year


def log(*a):
    print(*a, flush=True)


class ApiError(Exception):
    """Erreur d'API sans l'adresse appelée (elle contient la clé) : les journaux du dépôt sont publics."""

    def __init__(self, service, code):
        super().__init__(f'{service} a répondu {code}')
        self.code = code


def get_json(url, service, headers=None, tries=3):
    for i in range(tries):
        try:
            h = {'Accept': 'application/json', 'User-Agent': 'NovaIPTV-feed/1', **(headers or {})}
            with urllib.request.urlopen(urllib.request.Request(url, headers=h), timeout=30) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code == 429 and i + 1 < tries:
                time.sleep(2 + 3 * i)
                continue
            if e.code in (401, 403) or i + 1 == tries:
                raise ApiError(service, e.code) from None
        except Exception as e:
            if i + 1 == tries:
                raise ApiError(service, type(e).__name__) from None
            time.sleep(1 + i)


def tmdb(path, **q):
    bearer = len(TMDB_KEY) > 60 or TMDB_KEY.startswith('eyJ')
    params = {'language': 'fr-FR', **q}
    if not bearer:
        params['api_key'] = TMDB_KEY
    url = f'https://api.themoviedb.org/3{path}?{urllib.parse.urlencode(params)}'
    return get_json(url, 'TMDB', {'Authorization': f'Bearer {TMDB_KEY}'} if bearer else None)


def movie_min(m):
    """Champs utiles à l'appli (format compatible avec TmdbMovie.fromJson)."""
    return {
        'id': m['id'],
        'title': m.get('title') or m.get('name') or '',
        'original_title': m.get('original_title') or '',
        'release_date': m.get('release_date') or '',
        'vote_average': round(float(m.get('vote_average') or 0), 1),
        'poster_path': m.get('poster_path'),
        'backdrop_path': m.get('backdrop_path'),
        'overview': (m.get('overview') or '')[:600],
    }


def listing(path, pages=1, **q):
    out = []
    for p in range(1, pages + 1):
        j = tmdb(path, page=p, **q)
        out += [movie_min(m) for m in j.get('results', [])]
        if p >= j.get('total_pages', 1):
            break
    return out


def load(name, default):
    p = os.path.join(STATE, name)
    try:
        with open(p, encoding='utf-8') as f:
            return json.load(f)
    except FileNotFoundError:
        return default


def save(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, separators=(',', ':'))
    os.replace(tmp, path)


def best_backdrop(mid):
    j = tmdb(f'/movie/{mid}/images', include_image_language='null,fr,en')
    bs = j.get('backdrops') or []
    if not bs:
        return ''
    bs.sort(key=lambda b: (0 if b.get('iso_639_1') is None else 1, -float(b.get('vote_average') or 0)))
    return bs[0].get('file_path') or ''


def omdb_scores(imdb_id):
    q = urllib.parse.urlencode({'i': imdb_id, 'apikey': OMDB_KEY})
    j = get_json(f'https://www.omdbapi.com/?{q}', 'OMDb')
    if j.get('Response') == 'False':
        err = (j.get('Error') or '').lower()
        if 'limit' in err:
            raise RuntimeError('quota OMDb atteint')
        if 'invalid api key' in err:
            raise RuntimeError('clé OMDb refusée')
        return None
    rt = None
    for r in j.get('Ratings') or []:
        if r.get('Source') == 'Rotten Tomatoes':
            try:
                rt = int(r['Value'].rstrip('%'))
            except ValueError:
                pass

    def num(v, f):
        try:
            return f(v)
        except (TypeError, ValueError):
            return None

    return [rt, num(j.get('imdbRating'), float), num(j.get('Metascore'), int)]


def main():
    if not TMDB_KEY:
        sys.exit('TMDB_KEY manquante')

    # ------------------------------------------------------------ classements affichés à l'accueil
    trending = listing('/trending/movie/week')
    best = listing('/discover/movie', pages=2, primary_release_year=YEAR, sort_by='vote_average.desc',
                   **{'vote_count.gte': 150, 'include_adult': 'false'})
    if len(best) < 10:
        best = listing('/discover/movie', primary_release_year=YEAR, sort_by='popularity.desc', include_adult='false')
    french = listing('/discover/movie', pages=2, with_original_language='fr', primary_release_year=YEAR,
                     sort_by='popularity.desc', include_adult='false')
    french += listing('/discover/movie', pages=5, with_original_language='fr', sort_by='popularity.desc',
                      include_adult='false', **{'vote_count.gte': 30})
    log(f'classements : {len(trending)} tendances, {len(best)} meilleurs {YEAR}, {len(french)} français')

    # ------------------------------------------------------------ films couverts (notes + images)
    cover = []
    seen = set()

    def add(ms):
        for m in ms:
            if m['id'] not in seen:
                seen.add(m['id'])
                cover.append(m['id'])

    add(trending); add(best); add(french)
    add(listing('/movie/popular', pages=40))
    add(listing('/movie/top_rated', pages=25))
    for y in (YEAR, YEAR - 1, YEAR - 2):
        add(listing('/discover/movie', pages=10, primary_release_year=y, sort_by='popularity.desc', include_adult='false'))
    log(f'films couverts : {len(cover)}')

    # ------------------------------------------------------------ images de fond HD (cache 30 jours)
    backdrops = load('backdrops.json', {})
    todo = [i for i in cover if str(i) not in backdrops or NOW - backdrops[str(i)][1] > REFRESH_DAYS * 86400]
    done = 0
    for i in todo[:BACKDROP_BUDGET]:
        try:
            backdrops[str(i)] = [best_backdrop(i), NOW]
            done += 1
        except Exception as e:
            log('image', i, type(e).__name__)
        if done % 200 == 0:
            save(os.path.join(STATE, 'backdrops.json'), backdrops)
    save(os.path.join(STATE, 'backdrops.json'), backdrops)
    log(f'images HD : {done} mises à jour, {len(backdrops)} en cache')

    # ------------------------------------------------------------ notes OMDb (quota quotidien, cache 30 jours)
    scores = load('scores.json', {})
    if OMDB_KEY:
        todo = [i for i in cover if str(i) not in scores or (NOW - scores[str(i)]['at'] > REFRESH_DAYS * 86400)]
        used = 0
        for i in todo:
            if used >= OMDB_BUDGET:
                break
            k = str(i)
            try:
                imdb = scores.get(k, {}).get('imdb_id') or tmdb(f'/movie/{i}/external_ids').get('imdb_id') or ''
                s = omdb_scores(imdb) if imdb else None
                if imdb:
                    used += 1
                scores[k] = {'imdb_id': imdb, 's': s, 'at': NOW}
            except RuntimeError as e:
                log('OMDb :', e)
                break
            except Exception as e:
                log('notes', i, type(e).__name__)
            if used and used % 100 == 0:
                save(os.path.join(STATE, 'scores.json'), scores)
        save(os.path.join(STATE, 'scores.json'), scores)
        log(f'notes : {used} requêtes OMDb, {sum(1 for v in scores.values() if v.get("s"))} films notés')

    # ------------------------------------------------------------ flux publié
    feed = {
        'v': 1,
        'generated': dt.datetime.now(dt.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'),
        'year': YEAR,
        'trending': trending,
        'best': best,
        'french': french,
        # notes : [Rotten Tomatoes %, IMDb /10, Metacritic /100]
        'scores': {k: v['s'] for k, v in scores.items() if v.get('s') and any(x is not None for x in v['s'])},
        # images de fond : chemin TMDB (https://image.tmdb.org/t/p/<taille><chemin>)
        'backdrops': {k: v[0] for k, v in backdrops.items() if v[0]},
        'attribution': 'Données films : TMDB (non approuvé ni certifié par TMDB). Notes : OMDb API (CC BY-NC 4.0).',
    }
    save(os.path.join(FEED, 'v1.json'), feed)
    log(f"flux écrit : {os.path.getsize(os.path.join(FEED, 'v1.json')) // 1024} Ko")


if __name__ == '__main__':
    try:
        main()
    except ApiError as e:
        sys.exit(f'Échec : {e}')
