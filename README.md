# NovaIPTV · flux quotidien

Données publiques lues par l'appli NovaIPTV, recalculées chaque nuit par GitHub Actions :

- `feed/v1.json` : tendances de la semaine, meilleurs films de l'année, cinéma français,
  notes (Rotten Tomatoes, IMDb, Metacritic) et images de fond HD.
- `state/` : caches entre deux passages (limite le nombre d'appels aux API).

Aucune donnée d'utilisateur n'est collectée ni stockée ici.

Clés d'API dans les secrets du dépôt : `TMDB_KEY`, `OMDB_KEY`.

Ce produit utilise l'API TMDB mais n'est ni approuvé ni certifié par TMDB.
Notes : [OMDb API](https://www.omdbapi.com/) (CC BY-NC 4.0).
