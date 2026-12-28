# ilévia (MEL) pour Home Assistant

**Français** · [English](README.en.md)

Prochains départs et info trafic du réseau ilévia (Métropole Européenne de Lille), depuis
l'API open data de la MEL. Aucune clé d'API nécessaire.

> **Statut : version stable.** Les arrêts favoris, leurs prochains départs, les messages
> trafic par ligne et par arrêt et l'état des lignes de métro fonctionnent ; l'état lira
> plus de types de messages quand ils seront mieux connus. L'intégration s'installe avec
> HACS comme dépôt personnalisé (elle n'est pas encore dans la liste par défaut).

## Fonctionnalités

- **Arrêts favoris** : suivez des couples ligne + destination à un arrêt de bus ou de tram
  (par exemple *Gare Lille Flandres · 14 → Wattignies Marais*). Chaque couple a un capteur
  donnant l'heure de son prochain départ (Home Assistant affiche « dans 4 minutes »), les
  trois prochaines heures en attribut, et un capteur du départ suivant, désactivé par
  défaut. Le prochain départ porte aussi en attribut les messages trafic de sa ligne, sauf
  ceux réservés à une autre direction (« ► En direction de Marquette les Voiles, … »
  n'apparaît pas sur *14 → Wattignies Marais*), et les heures de ses départs supprimés à
  venir (attribut `cancelled`).
- **Lignes favorites**, métro compris : le nombre de messages trafic publiés sur la ligne,
  avec leurs textes et leurs liens en attribut. Le seul moyen de suivre le métro, qui n'a
  pas de départs en temps réel.
- **État du métro** : une ligne de métro suivie a aussi un capteur *Aucun incident* /
  *Ralentie* / *Interrompue*, avec la cause, depuis quand (le début annoncé, sinon la
  publication du message : le flux ne donne pas de début), la fin annoncée, et le tronçon
  et la direction quand le message les donne. Il lit les messages d'incident en temps réel
  (« …la ligne 1 du métro est interrompue jusque 13h55 environ ») et revient à *Aucun
  incident* à la fin annoncée, même si le message reste publié des heures.
  Il lit aussi les interruptions du soir (« ► interruption de 22h30 à la fin de service ») :
  interrompue à partir de 22h30, sans heure de fin, jusqu'à la reprise du service le matin.
  Une interruption « toujours en cours » n'a plus de fin annoncée : la ligne reste
  interrompue, sans heure de fin, jusqu'au prochain message d'incident, 2 heures au plus.
  Les fermetures prévues à des jours donnés (« les dimanches 6 et 13 décembre ») et les
  autres messages sans fin annoncée ne sont pas encore lus.
  Les stations fermées (« La station de métro RIHOUR est actuellement non desservie ») sont
  listées dans l'attribut `closed_stations`, sans changer l'état : la ligne circule. Le flux
  n'annonce pas la réouverture : une station y reste tant que son message est publié,
  jusqu'à 24 heures.
- **Messages de l'arrêt** : chaque arrêt favori compte aussi les messages qui le disent non
  desservi ou déplacé (trouvés dans le texte des messages, là où le réseau l'écrit), et
  ceux qui suppriment un départ de cet arrêt (« Ce 09/12, le départ suivant n'est pas
  réalisé :► Tourcoing Centre vers Gare Lille Flandres : 10h41 »), tant que ce départ est
  à venir. Le nom de l'arrêt doit être écrit en entier dans le message : « Roubaix vers
  Lille » ne désigne aucun arrêt.
- Un capteur de diagnostic donne l'heure du dernier message trafic du réseau, et ce
  message (sa ligne, son texte et ses liens) en attribut.
- Seuls les favoris sont interrogés : une requête par minute pour tous les arrêts favoris
  à la fois, une toutes les 2 minutes pour les messages trafic (un incident de métro peut
  être fini en quelques minutes).

Hors périmètre pour l'instant : V'Lille, parkings relais.

## Installation

Nécessite Home Assistant 2026.3 ou plus récent.

[![Ouvrir votre instance Home Assistant et ce dépôt dans HACS.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=b0bbywan&repository=ilevia-ha&category=integration)

- **HACS** : le bouton ci-dessus ouvre ce dépôt dans votre HACS (comme dépôt personnalisé
  tant que l'intégration n'est pas dans le catalogue par défaut). Téléchargez *ilévia
  (MEL)*, puis redémarrez Home Assistant.
- **À la main** : copiez `custom_components/mel_ilevia` dans votre dossier de
  configuration, puis redémarrez Home Assistant.

## Utilisation

[![Ouvrir votre instance Home Assistant et commencer à configurer ilévia (MEL).](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=mel_ilevia)

1. Cliquez sur le bouton ci-dessus, ou allez dans **Paramètres → Appareils et services →
   Ajouter une intégration → ilévia (MEL)** : rien à saisir.
2. Sur l'entrée ilévia, **Ajouter un arrêt** : cherchez-le par son nom (accents et casse
   ignorés), choisissez-le, puis cochez les couples ligne → destination à suivre. La liste
   montre les départs en ce moment ; pour une ligne qui ne circule pas (la nuit, une ligne
   peu fréquente), choisissez-la sous *Autre ligne* et saisissez sa destination.
3. Pour changer plus tard les couples d'un arrêt, reconfigurez-le depuis son menu.
4. **Suivre une ligne** pour compter ses messages trafic : le métro en tête de liste.

Quand rien ne part bientôt (la nuit), un capteur de départ est *inconnu* ; les capteurs
ne sont *indisponibles* que si l'API open data est injoignable.

Les compteurs portent sur les messages *publiés* : le même texte republié chaque matin
compte une fois, mais un message peut annoncer un changement à venir (« les dimanches 6
et 13 ») ou survivre à l'incident qu'il signale.

### Les messages sur un tableau de bord

Chaque attribut `messages` (capteurs de ligne, d'arrêt, de départ et du dernier message)
liste les messages avec leur `text` complet, un `summary` d'une ligne (la première
phrase, sans le « Actuellement » du début, 110 caractères au plus), les `details` qui
suivent (vides quand le résumé dit tout), et leur date de mise à jour `updated`. Une
carte Markdown peut alors les afficher de façon compacte, une ligne par message avec son
heure de publication (« hier 13:38 » : un message reste publié 24 heures, un incident de
la veille aurait sinon l'air actuel), le reste dépliable au clic ; pour un arrêt
(adaptez le préfixe des entités) :

```yaml
type: markdown
title: Gare Lille Flandres
content: >-
  {%- set ns = namespace(seen=[]) -%}
  {%- for s in integration_entities('mel_ilevia')
       | select('search', '^sensor\.gare_lille_flandres_') -%}
  {%- for m in state_attr(s, 'messages') or [] if m.text not in ns.seen -%}
  {%- set ns.seen = ns.seen + [m.text] %}
  {%- set t = as_local(as_datetime(m.updated)) %}
  {%- set days = (now().date() - t.date()).days %}
  {%- set when = t.strftime('%H:%M') if days == 0 else ('hier ' if days == 1 else t.strftime('%d/%m ')) ~ t.strftime('%H:%M') %}
  {% if ns.seen | count > 1 %}<hr>{% endif %}{% if m.details %}<details><summary><b>{{ m.line }}</b> {{ when }} · {{ m.summary }}</summary>{{ m.details | replace('\n', '<br>') }}</details>{% else %}<div><b>{{ m.line }}</b> {{ when }} · {{ m.summary }}</div>{% endif %}
  {%- endfor -%}
  {%- endfor -%}
  {%- if not ns.seen %}Aucun message.{% endif %}
```

Les retours à la ligne des détails deviennent des `<br>` (une carte Markdown joint les
lignes du HTML), et un trait sépare les messages, dépliés ou non.

#### Ligne de métro

Pour une ligne de métro suivie, ici M1 : son état en tuile, l'incident en cours (affiché
seulement à ce moment-là) et ses messages. Les identifiants d'entité suivent la langue de
l'instance : `sensor.ilevia_m1_etat` et `sensor.ilevia_m1_messages_trafic` en français,
`sensor.ilevia_m1_state` et `sensor.ilevia_m1_traffic_messages` en anglais. Remplacez-les
aux quatre endroits marqués ci-dessous, les deux modèles compris.

```yaml
type: vertical-stack
cards:
  - type: tile
    entity: sensor.ilevia_m1_etat  # 1. En anglais : sensor.ilevia_m1_state
    name: Métro M1
  - type: conditional
    conditions:
      - condition: state
        entity: sensor.ilevia_m1_etat  # 2. En anglais : sensor.ilevia_m1_state
        # Listés plutôt que « state_not: no_incident », qu'un identifiant mal saisi remplirait.
        state:
          - slowed
          - interrupted
    card:
      type: markdown
      # 3. Le capteur d'état à nouveau, sur la première ligne du modèle.
      content: >-
        {%- set s = 'sensor.ilevia_m1_etat' -%}
        {#- Rendu même quand la carte est masquée : pas d'attribut sans incident. -#}
        {%- set since = state_attr(s, 'since') -%}
        {%- set until = state_attr(s, 'until') -%}
        {%- set start = ' depuis ' ~ as_timestamp(since) | timestamp_custom('%H:%M') if since else '' -%}
        {%- set end = " jusqu'à " ~ as_timestamp(until) | timestamp_custom('%H:%M') if until else (" jusqu'à la fin de service" if 'fin de service' in (state_attr(s, 'message') or '') else ', fin inconnue') -%}
        {#- Majuscule initiale seulement : « Essais Alstom en cours » garde son nom. -#}
        {%- set cause = state_attr(s, 'cause') or 'incident' -%}
        <ha-alert alert-type="{{ 'error' if is_state(s, 'interrupted') else 'warning' }}"
        title="{{ state_translated(s) }}{{ start }}{{ end }}">
        {{- cause[:1] | upper }}{{ cause[1:] -}}
        {%- if state_attr(s, 'section') %}, entre {{ state_attr(s, 'section') | join(' et ') }}{% endif -%}
        {%- if state_attr(s, 'direction') %}, direction {{ state_attr(s, 'direction') }}{% endif -%}
        </ha-alert>
  - type: markdown
    title: Messages M1
    # 4. En anglais : sensor.ilevia_m1_traffic_messages
    content: >-
      {%- for m in state_attr('sensor.ilevia_m1_messages_trafic', 'messages') or [] %}
      {%- set t = as_local(as_datetime(m.updated)) %}
      {%- set days = (now().date() - t.date()).days %}
      {%- set when = t.strftime('%H:%M') if days == 0 else ('hier ' if days == 1 else t.strftime('%d/%m ')) ~ t.strftime('%H:%M') %}
      {% if not loop.first %}<hr>{% endif %}{% if m.details %}<details><summary><b>{{ when }}</b> · {{ m.summary }}</summary>{{ m.details | replace('\n', '<br>') }}</details>{% else %}<div><b>{{ when }}</b> · {{ m.summary }}</div>{% endif %}
      {%- else %}Aucun message.{% endfor %}
```

Pendant une interruption publiée à 14:52 et annoncée « jusque 15h10 », la deuxième carte
affiche *Interrompue depuis 14:52 jusqu'à 15:10 — Défaut sur une rame, entre GARE LILLE
FLANDRES et RIHOUR, direction CHU-EURASANTE*, et disparaît à 15:10. L'aperçu de l'éditeur
de cartes montre toujours une carte conditionnelle, vide sans incident : sur le tableau de
bord, elle est masquée. La carte des messages liste ce qui est *publié* : le message
d'incident y reste des heures après sa fin, pas l'état. Une fermeture prévue est republiée
chaque nuit : son heure est celle de la dernière publication, pas celle de la fermeture.

## Suppression

Pour ne plus suivre un arrêt ou une ligne, supprimez-le depuis son menu sur l'entrée
ilévia : son appareil et ses capteurs partent avec. Pour supprimer l'intégration,
supprimez l'entrée ilévia dans **Paramètres → Appareils et services**, puis, si elle a été
installée avec HACS, retirez-la de HACS (ou supprimez `custom_components/mel_ilevia`) et
redémarrez Home Assistant.

## Source des données

[OGC API Features du portail open data de la MEL](https://data.lillemetropole.fr/geoserver/ogc/features/v1/collections)
(collections `dsp_ilevia:*`). Limites connues des données :

- pas de départs en temps réel pour le métro (perturbations seulement) ;
- des heures estimées seulement, pas d'horaires théoriques : pas de calcul de retard ;
- les messages trafic n'ont pas de période : un message publié peut annoncer un
  changement à venir ou conditionnel, pas forcément en vigueur.

Ce projet n'est affilié ni à ilévia, ni à Keolis, ni à la Métropole Européenne de Lille.
L'icône de l'intégration est l'icône non modifiée de l'appli officielle ilévia
([App Store](https://apps.apple.com/fr/app/il%C3%A9via/id429143032), récupérée le 04/12/2026),
marque de Keolis Lille Métropole, utilisée uniquement à des fins d'identification.

## Développement

```bash
uv venv --python 3.14 && uv pip install --group dev
.venv/bin/pytest
.venv/bin/ruff check . && .venv/bin/ruff format --check .
.venv/bin/mypy .
python scripts/record_fixtures.py   # rafraîchit les réponses d'API enregistrées
```

Le client d'API, `pyilevia`, vit dans `custom_components/mel_ilevia/pyilevia/` et ne doit
pas importer Home Assistant : il est destiné à devenir un paquet autonome.

## Licence

MIT
