# Rodovnik

Lokalna aplikacija za ročno sestavljanje in pregledovanje družinskih dreves.
Namenjena je enemu raziskovalcu brez prijave v domačem omrežju: na računalniku
ureja drevo, na telefonu predvsem pregleduje ter občasno vnese podatek ali sliko.

- [Trenutna arhitektura in podatkovna pravila](docs/SYSTEM.md) — tehnični pregled.
- [Backlog](TODO.md) — naslednje faze in odprte odločitve.
- [Navodila za agente](AGENTS.md) — način dela v repozitoriju.

## Namestitev in zagon

Potrebuješ Python 3.12+, `uv` ter FFmpeg in FFprobe na sistemski poti za zvok
in video. Knjižnice za HEIC/HEIF in PDF se namestijo s projektnimi odvisnostmi.

```sh
uv sync --locked
uv run matricula web
```

Odpri [http://127.0.0.1:5000](http://127.0.0.1:5000). Če so vrata zasedena:

```sh
uv run matricula web --port 8765
```

Za dostop s telefona v istem omrežju:

```sh
uv run matricula web --host 0.0.0.0 --port 5000
```

Na telefonu uporabi dejanski naslov računalnika, na primer
`http://192.168.1.20:5000`. Različica brez prijave je namenjena lokalni uporabi;
javna vključitev v spletno stran je prihodnja faza.

## Podatki in okolje

Privzeta zbirka je `data/matricula.db`, datoteke gradiva pa so v `data/media/`.
Pot je relativna glede na mapo zagona. Drugo mapo izbereš z:

```sh
uv run matricula web --data-dir /pot/do/rodoslovnih-podatkov
```

Argument ima prednost pred okoljsko spremenljivko `RODOVNIK_DATA_DIR`.
Ob ponovnem zagonu uporabi isto mapo. Lokalnih zbirk, izvozov in poverilnic ne
vključuj v Git, tudi če so zunaj privzete izključene mape `data/`.
Obstoječa baza se ob zagonu nadgradi; ročno urejanje SQL ali JSON ni potrebno.

Zagon in ročni poteki so preverjeni na macOS ter v Chromiumu v namiznem in
mobilnem prikazu. Dejanski preizkus na Linuxu je odložen do faze G tik pred
vključitvijo v spletno stran; za zdaj ni praktično preverjen.

## Drevesa, osebe in dogodki

Na **Moja drevesa** ustvari zbirko z unikatnim imenom, eno od 24 ikon in eno
od osmih barv. Svinčnik na kartici omogoča spremembo imena in videza. Ikona je
vidna ob imenu na kartici ter v navigaciji odprtega drevesa. Imena so unikatna
tudi ob razlikah v velikosti črk in odvečnih presledkih.

Dodaj prvega znanega prednika: vsaj ime ali priimek ter spol moški ali ženski.
Standardna polja vključujejo poklic in kraj bivanja; začetno rojstvo in smrt
lahko vneseš v istem obrazcu. Na voljo so prikazno ime, različice imen, opis
ter dodatni pari naziv–vrednost, tudi več z enakim nazivom.

Življenjska dogodka sta **rojstvo** in **smrt**; **poroka** pripada zakonu.
Krst ni samostojen dogodek: krstna knjiga je vir za rojstvo. Datum, kraj, opis
in dodatni podatki dogodka so ločeni od podatkov osebe. Vnesi samo znane dele
datuma: leto, mesec ali dan; podprti so približno, pred, po in razpon. Samo
razpon odpre drugi datum. Neznan datum ostane prazen, brez izmišljene natančnosti.

## Ogled, drevo in družinske vezi

Drevo se odpre v načinu **Ogled** (oko), z vnesenimi podatki in gradivom osebe
ali izbranega zakona. **Urejanje** (svinčnik) odpre obrazce ob drevesu, na
telefonu pod njim. Prazni razdelki v ogledu niso prikazani. Pri otrocih sta
navedena razpoložljiva datuma rojstva in smrti.

Z gumboma +/− ali koleščkom spreminjaš povečavo, z vlečenjem oziroma smernimi
tipkami premikaš drevo. **Prilagodi** pokaže prikazani del; izbereš lahko število
generacij. Na računalniku prehod miške čez osebo odpre predogled brez spremembe
izbrane osebe; na telefonu podatke odpreš z dotikom.

- Pod 35 % so prikazane inicialke v okvirčku barve spola; od 35 do 70 % imena
  in letnice brez avatarjev; od 70 % profilna fotografija ali avatar.
- Profilna sličica je 160 × 160; od 180 % se uporabi izrez polne shranjene slike.
  Nad poročno črto je datum, pri srednji oddaljenosti letnica, pri največji nič.
- Hkrati se izriše največ 250 oseb. Preverjen je tudi izbor iz širokega drevesa
  s 1000 osebami; to ni zagotovilo enake odzivnosti pri poljubno veliki zbirki.

Pri osebi izberi **Dodaj otroka**, **Dodaj starše** ali **Dodaj moža/ženo**.
Obrazec se pokaže šele po kliku. Ustvariš lahko sorodnika ali povežeš obstoječega.
Otrok privzeto dobi očetov priimek, novi oče otrokov priimek; ročni popravki
ostanejo. Drugega starša predlaga časovno ustrezen zakonec, sicer izbereš ročno
med zakonci, drugimi osebami nasprotnega spola ali neznanim staršem. Pri
prekrivajočih se zakonih oziroma nezadostnih datumih ni samodejne izbire.

Oseba ima lahko več zakonov, starševstvo pa ne zahteva poroke. Podprti so tudi
posvojitelji, rejniki in skrbniki. Nov zakon zahteva dve osebi in nastane pri
dodajanju zakonca. Ločitev ima svoje podatke; datum ločitve se pokaže pri **Da**.

Zavihki **Drevo · Osebe · Viri · Gradiva · Kopije** pripadajo odprtemu drevesu.
Preglednica oseb omogoča iskanje in razvrščanje po priimku, rojstvu ali smrti;
neznani datumi so na koncu. Povezave vodijo do staršev, skrbnikov in zakonov.

## Shranjevanje in viri

Nove zapise potrdiš z gumbom; obstoječa polja se shranjujejo, ko jih zapustiš.
**Ctrl+S / Cmd+S** shrani odprti obrazec in po uspehu zeleno pokaže **Shranjeno**.
Neveljaven podatek ostane za popravek. Če druga naprava spremeni isto polje,
obrazec primerja vrednosti in ponudi izbiro ali ročno uskladitev. Veljavna druga
polja se lahko shranijo neodvisno.

Vir dodajaš pri izbrani osebi, ki je že označena, ali v zavihku **Viri**.
Povezane osebe izbereš s potrditvenimi polji z imeni in letnicami. Vir ohrani
vrsto knjige, župnijo, knjigo, stran, povezavo in relativno pot do izrezka.
Navedba vira je lahko vezana na osebo, dogodek, zakon ali določen podatek.
Nepopoln vir dopolniš pozneje; pri njem lahko dodaš in predvajaš gradivo.

## Fotografije in drugo gradivo

Gradivo dodaj pri osebi, zakonu ali viru; povezava z odprtim zapisom se nastavi
samodejno. Zadostuje datoteka, naslov, opis, datum/obdobje, izvor in dodatne
povezave pa lahko dopolniš pozneje. Ena fotografija je lahko povezana z več osebami.
Slike pregleduješ tudi v polni shranjeni ločljivosti, PDF odpreš ali preneseš,
MP3 poslušaš in MP4 predvajaš. Slike in video imajo rahlo zaobljene robove.

Pri nalaganju slike osebi lahko takoj označiš profilno fotografijo. Kvadratni
izrez določiš z drsniki ali premikanjem izbora; shranijo se koordinate, ne nova
arhivska slika. Vsaka oseba ima eno trenutno izbiro, prikazano okroglo namesto
avatarja. Celotna končna fotografija ostane na voljo.

**Gradiva** omogočajo iskanje ter filtre po vrsti, **Nepovezano** in **Nepopolno**.
Odstranitev povezave ohrani datoteko. Premik v koš zahteva potrditev in je ločen
od odpiranja koša. Obnovitev vrne veljavne povezave; **Izprazni koš** po posebni
potrditvi trajno odstrani koš samo tega drevesa in nima razveljavitve. Profilna
izbira slike v košu miruje; obnovitev stare slike ne prepiše novejše izbire.

Shranjujejo se samo **JPEG, PNG, PDF, MP3 in MP4**. HEIC/HEIF in MOV se lokalno
pretvorita; vhodni izvirniki ostanejo le začasno med obdelavo in se odstranijo
tudi ob napaki ali preklicu. Že ustrezne datoteke se ne kodirajo po nepotrebnem.
HDR, večslikovni HEIF in nepodprti večkratni tokovi se jasno zavrnejo.

Privzete meje so 512 MiB na datoteko (`RODOVNIK_MAX_UPLOAD_BYTES`), dve uri
posnetka (`RODOVNIK_MAX_MEDIA_SECONDS`) in 80 milijonov slikovnih pik. Hkrati
tečeta dve obdelavi, največ štiri so sprejete; pretvornik ima desetminutno omejitev.
Prekinjena opravila se ob zagonu označijo in začasni vhodi odstranijo. Napaka
zamenjave ohrani prejšnje uporabno gradivo. Podrobnosti pretvorb so v tehničnem opisu.

## Brisanje in razveljavljanje

Pred brisanjem osebe vidiš prizadete dogodke, vezi, zakone in povezave gradiva.
Sorodniki in datoteke ostanejo. Zakon s preostalim partnerjem se ohrani, prazen
zakon se odstrani. Rojstvo ali smrt lahko izbrišeš posebej.

**Razveljavi** ali **Ctrl+Z / Cmd+Z** odpre največ deset sprememb v pomnilniku
odprte strani. Urejanje pokaže podatek in prehod nazaj na staro vrednost;
izbrisana oseba kompaktno kartico samo vnesenih podatkov, dogodkov in povezav.
Klik **Razveljavi** neposredno povrne izbrani korak in ga odstrani iz seznama.
Dodajanje osebe ni razveljavljivo in ne zasede mesta. Ni »Združi«, ponovitve ali
razreševanja konfliktov pri undo. Zasedena povezava prepreči povrnitev in zahteva
predhodno ročno odstranitev; manjkajočih sorodnikov aplikacija ne ustvari.

Manjkajoča datoteka ne prepreči povrnitve opisa, osebe ali njenih povezav.
Obstoj datoteke je zahtevan pri vračanju samega gradiva. Trajno odstranjene
datoteke ni mogoče vrniti. Osvežitev, običajna navigacija ali zaprtje strani
pozabijo zgodovino; druge naprave in zavihki je ne delijo.

Rdeči koš na kartici drevesa odpre trajno brisanje. Pred potrditvijo obkljukaj
število oseb, povezav in gradiv, napiši **izbriši** ter pritisni gumb z imenom
drevesa. Celotno brisanje drevesa nima razveljavitve.

## Varnostne kopije in obnovitev

V odprtem drevesu izberi **Kopije → Prenesi varnostno kopijo ZIP**. Ime je
`kopija-rodovnika_<ime-drevesa>_YYYY-MM-DD_HH-MM.zip`; čas je Europe/Ljubljana.
Arhiv vsebuje podatke drevesa in dostopne končne datoteke, brez koša, njegovih
povezav in profilnih izrezov slik iz koša. Ne vključuje drugih dreves, vhodnih
izvirnikov, delovnih pretvorb ali undo zgodovine. Kopije niso periodične;
običajno jih sprožiš ročno. ZIP shrani tudi na drug nosilec.

Manjkajoča aktivna datoteka sproži opozorilo, ne prepreči kopije. ZIP vsebuje
poročilo `MANJKAJOCE-DATOTEKE.txt`; njeni metapodatki in povezave ostanejo v
`manifest.json` pod `unavailable`, pri obnovitvi pa se ne aktivirajo.

Za obnovitev izberi ZIP in **Preveri kopijo in pokaži razlike**. Kompaktna
primerjava pokaže zeleno dodano, rdeče odstranjeno in rumeno spremenjeno; vrednosti
so v ločenih okvirčkih s puščico. Koš ni del primerjave. Prvih deset postavk je
vidnih takoj, **Razširi** pokaže ostale. Nato preglej cilj in potrdi nadomestitev.

Pred prepisom se samodejno pripravi in prenese kopija trenutnega stanja brez
koša, s pripono `_povozena-verzija.zip`. Če izvoz ne uspe, se drevo ne spremeni.
Po uspehu ostane tudi povezava za ponovni prenos. Ta povezava je začasna; ZIP
shrani pri sebi. Obnovitev nima undo; povratek omogoča druga kopija.

Obnovitev zamenja samo odprto drevo in ohrani njegovo ime, ikono in barvo.
Poškodovan arhiv ali zastarel predogled ne spremeni podatkov. Drugi odprti pogledi
obnovljenega drevesa zahtevajo ponovno nalaganje; njihovi stari vpisi in opravila
ne smejo več spreminjati novega stanja. Druga drevesa ostanejo nedotaknjena.
Stare kopije s košem ostanejo berljive, čeprav ga nove ne vključujejo.

## Razvoj

```sh
uv run ruff check .
uv run ruff format --check .
uv run basedpyright
uv run pytest
```

Testi uporabljajo začasne zbirke in preverjajo spletne poteke, shranjevanje,
ločenost dreves, družinske vezi, datume, konflikte, pretvorbe, profilne izreze,
razveljavitve in kopije. Tehnične vstopne točke so v [SYSTEM.md](docs/SYSTEM.md),
prihodnje delo pa izključno v [TODO.md](TODO.md).
