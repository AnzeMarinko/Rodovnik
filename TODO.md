# Backlog

Tukaj je samo prihodnje delo. Trenutno delovanje opisujeta [README](README.md)
in [tehnični pregled](docs/SYSTEM.md); navodila za razvoj so v [AGENTS.md](AGENTS.md).
Ročni del aplikacije je izveden. GEDCOM/JSON/PDF, združevanje dreves,
pridobivanje knjig, transkripcija, LLM in javni dostop še niso izvedeni.

## Nadaljevanje po TODO

1. Preberi navodila, trenutno stanje sistema in naslednjo nezačeto fazo.
   Preveri kodo in teste; obstoječega delovanja ne razvijaj znova.
2. Dogovorjeni vrstni red je A–G spodaj. Vse faze so trenutno nezačete.
   Nadaljuj morebitno že začeto delo, preden odpiraš naslednjo fazo.
3. Pred izvedbo naslednje faze razjasni njene odprte odločitve in pripravi
   izvedljiv obseg. Rutinske tehnične izbire razreši sam; vprašaj o spremembah
   pomena podatkov ali obsega. Backlog sam ne pomeni dovoljenja za avtomatizacijo
   ali objavo. Ne zahtevaj ponovnega opisa projekta.
4. Aktivne naloge in preostala vprašanja vodi tukaj. Po izvedbi prenesi veljavna
   pravila v opis trenutnega sistema in zaključene naloge odstrani; ne dodajaj
   ločenih trajnih dnevnikov izvedbe ali zaključenih načrtov.
5. Ohrani vrstni red faz in dogovore. Ne uvajaj Efforta in ničesar ne objavljaj
   v Kaiber GitLab. Preizkus Linux ostaja pred vključitvijo v spletno stran v G.

## 1. Faza A — Uvoz in izvoz dreves: GEDCOM, JSON in PDF

**Namen:** obstoječe rodoslovne podatke prenesti v aplikacijo ter dopolnjeno drevo
izvoziti za druga orodja ali kot izbran prikaz v PDF.

- Predviden je uvoz GEDCOM 5.5.1 in 7.0. Uvoz se vedno izvede v prazno oziroma
  novo drevo; nikoli neposredno v že napolnjeno drevo.
- Ohranijo se osebe, dogodki, sorodstvene vezi in razpoložljive navedbe virov.
  Uvoženi podatki brez matičnega vira ne dobijo izmišljene župnije ali knjige.
- Uvoz šteje kot en korak v obstoječem desetstopenjskem undo odprte strani.
  Ločenost dreves in obseg povrnitve morata ostati jasna; izvedbo uvoza
  je treba uskladiti s trenutno neposredno razveljavitvijo brez združevanja vrednosti.
- Izvoz GEDCOM in predvideni izvoz JSON ohranita podatke o viru, predvsem
  župnijo, knjigo, stran in relativno referenco na izrezek, kadar obstajajo.

- Izvoz PDF omogoča izbiro vsebine drevesa: določeno linijo med dvema osebama
  ali izhodiščno osebo z ločeno globino prednikov in potomcev.
- Pri PDF se izbere tudi obseg prikazanih podatkov: samo ime, priimek in letnice,
  vsi razpoložljivi podatki ali izbrana kombinacija polj. Izvoz ne spreminja drevesa.

**Pred izvedbo razjasni:** različico oziroma različici izvoza, prenos fotografij
in drugih medijev ter ohranitev nestandardnih podatkov. Za PDF razjasni postavitev,
paginacijo, fotografije in nabor izbirnih polj. Določi tudi, kako se v
uvoženem drevesu izbere začetni prednik za raziskovanje: vprašanje
`imported-starting-person` v domenskem modelu je še odprto.

## 2. Faza B — Primerjava in izbirno združevanje dveh dreves

**Namen:** raziskovalec lahko podatke iz ločenega, na primer uvoženega drevesa,
premišljeno prenese v svoje drevo.

- Dve drevesi sta prikazani hkrati. Raziskovalec lahko osebo povleče k osebi v
  drugem drevesu in ju predlaga za združitev v eno osebo ciljnega drevesa.
- Nasprotujoče si vrednosti se primerjajo podobno kot pri Git konfliktu:
  izbira leve, desne ali ročno usklajene vrednosti. Git je prispodoba vmesnika,
  ne zahteva po trajni zgodovini vseh vrednosti.
- Za preostale osebe in sorodstvene vezi raziskovalec izrecno izbere, kaj naj
  se prenese. Ujemanje imen samo po sebi ne pomeni potrditve iste osebe.
- Upoštevati je treba dogodke, vire, gradivo in strukturne omejitve obeh dreves;
  neizbrani podatki se ne prenesejo samodejno.

**Pred izvedbo razjasni:** ali gre za kopiranje ali premikanje, kaj ostane v
izvornem drevesu, kako se obravnavajo vezi do neizbranih oseb in kako se tak
prenos razveljavi. To pokriva vprašanje `future-merge-boundaries`; odgovori še
niso določeni.

## 3. Faza C — Pridobivanje matičnih knjig in strani za lokalno raziskovanje

**Namen:** iz izbranih povezav Matricula Online pridobiti dovoljeno gradivo,
ki ga lahko raziskovalec nadalje pregleduje in obdeluje lokalno.

- Pred izvedbo preveri takrat veljavne pogoje dostopa in licenco. Način
  pridobivanja mora ostati skladen z njima.
- Raziskovalec izbere župnijo oziroma knjigo. Prenosi imajo omejevanje zahtevkov,
  ponovne poskuse in možnost nadaljevanja brez ponavljanja že uspešnih prenosov.
- Vsaka stran ohrani župnijo, natančno knjigo, številko strani in razpoložljivo
  izvorno povezavo. Stran in poznejši izrezki ostanejo sledljivi do istega vira.
- Pridobivanje strani samo po sebi ne sproži pošiljanja zunanjemu modelu.
  Raziskovalni del je namenjen večjemu zaslonu; telefon ostaja za pregled in
  običajne ročne vnose.

**Pred izvedbo razjasni:** dejansko dovoljene možnosti dostopa in prenosa,
izbiro obsega knjige ter potrebno opremo Linux za obdelavo.

## 4. Faza D — Lokalni prepisi in izbor uporabnih strani ter zapisov

**Namen:** zmanjšati ročno pregledovanje in stroške zunanjih modelov z lokalnim
prepoznavanjem ter predlogi uporabnega gradiva.

- Tehnično izhodišče je Kraken za razpoznavanje postavitve in grobi prepis
  zgodovinske pisave. Primernost modelov je treba preveriti na dejanskih
  dovoljenih primerih, ne predpostaviti iz imena modela.
- Hranijo se lokalni prepisi, koordinate vrstic in povezave do strani, skupaj
  s podatki o uporabljeni obdelavi. Nadaljevanje uporabi shranjene rezultate.
- Iskanje uporablja izbrane priimke, njihove različice, kraje in hišne številke
  ter omogoča omejevanje po obdobju ali vrsti strani. Predlogi niso dokončne
  odločitve o relevantnosti.
- Raziskovalec lahko sam označi uporabno stran, vrstico ali zapis, tudi kadar
  ga samodejno iskanje spregleda. Izrezek naj zajame celoten potreben zapis in
  po potrebi glave stolpcev.
- Pred nadaljnjo obdelavo vidi izrezek, razpoložljiv lokalni prepis in razlog
  za izbor. Izbor cele strani ne pomeni dovoljenja za pošiljanje cele strani LLM.

**Pred izvedbo razjasni:** modele in praktično kakovost prepoznave, pravila
izreza celotnega zapisa ter kdaj spremenjen vhod ali nastavitev zahteva novo
obdelavo. Ponovna obdelava že obdelanega gradiva naj bo zavestna izbira.

## 5. Faza E — Potrjena obdelava izrezkov z LLM

**Namen:** iz izbranega izrezka dobiti natančnejši izvirni prepis, slovenski
prevod in strukturirane rodoslovne podatke z nadzorovanimi stroški.

- Tehnično izhodišče je Gemini. Aktualni model in odjemalec se preverita ob
  izvedbi; ime iz začetne specifikacije ni trajno zagotovilo združljivosti.
- Pred vsakim pošiljanjem raziskovalec vidi predlagano gradivo in potrdi izbor.
  Kadar je izvedljivo, vidi tudi oceno žetonov oziroma stroška. Potrjevanje
  posameznih izrezkov ali skupin je treba še natančneje določiti.
- Zunanji model privzeto prejme samo potrjene izrezke, lokalni grobi prepis in
  potreben raziskovalni kontekst. Cela stran je dovoljena samo kot posebej
  izrecno dogovorjen posamičen kalibracijski primer ob ustreznih pogojih vira.
- Prepis in prevod iz nemščine oziroma latinščine v slovenščino se shranita
  skupaj s strukturiranim rezultatom, negotovostmi, vrsto knjige in izvorom.
  Standardna polja ne smejo izriniti drugih navedb, kot sta grunt ali vzrok
  smrti; te ostanejo kot dodatni podatki ali opomba.
- Rezultati lokalne in LLM obdelave, napredek ter razpoložljiva poraba se
  shranjujejo in ponovno uporabijo, da se plačani klici ne ponavljajo po
  nepotrebnem. Neuspešen ali neveljaven odgovor ne postane preverjeno dejstvo.
- Raziskovalec primerja izrezek, prepis, prevod in obstoječe ročne podatke ter
  potrdi, popravi ali zavrne rezultat. Spori z obstoječim podatkom zahtevajo
  izbiro vrednosti ali ročno uskladitev.

**Pred izvedbo razjasni:** veljavnost shranjenega rezultata ob spremembi modela,
poziva ali izrezka, ravnanje po prekinitvi klica ter razmerje med hrambo rezultatov
obdelave in kratkim undo ročnih popravkov. To sta različni vrsti podatkov;
deset korakov undo ne določa samodejno politike hrambe prepisov.

## 6. Faza F — Lokalni predlogi povezav in preverjanje obstoječega drevesa

**Namen:** iz navedb o rojstvih v krstnih knjigah ter poročnih in mrliških zapisov predlagati povezave med
osebami ter dopolnitve ali popravke že vnesenih podatkov.

- Povezovanje je lokalno in deterministično, brez klicev LLM. Uporablja imena,
  časovne omejitve, kraje, hišne številke in druge razpoložljive podatke.
- Raziskovanje izhaja iz znanega prednika in lahko preveri že ročno vnesene
  letnice ali imena ter predlaga dodatne podatke iz knjig.
- Dvoumna ujemanja in zgodovinska neskladja so vidni predlogi za pregled;
  obstoječe osebe se ne združijo zgolj zaradi podobnega imena.
- Zapisi imajo stanje nepreverjeno, preverjeno ali zavrnjeno. Raziskovalni pogled
  omogoča filtriranje po priimku, župniji in stanju preverjanja.
- Potrjeni podatki ohranijo povezave do zapisov, vrste knjige in izrezkov.
  Raziskovalec lahko dopolnitev sprejme, zavrne ali ročno uskladi.

**Pred izvedbo razjasni:** pravila ujemanja in pragove zanesljivosti ter kako se
potrjene oziroma zavrnjene povezave upoštevajo ob ponovni analizi. Za uporabo
rezultatov faza potrebuje strukturirane zapise, ne zgolj slik strani.

## 7. Faza G — Vključitev v spletno stran in drugi uporabniki

**Namen:** po preverjeni lokalni uporabi aplikacijo vključiti kot dodatni servis
v uporabnikovo spletno stran in pozneje omogočiti dostop drugim uporabnikom.

- To je ločena prihodnja zasnova. Sedanja uporaba brez prijave velja samo za
  lokalno omrežje in se ne prenese samodejno v javno okolje.
- Pred izvedbo določi prijavo, pravice dostopa do dreves in gradiv, način
  sodelovanja, ločenost podatkov ter pravila deljenja in varnostnih kopij.
- Tik pred vključitvijo v spletno stran izvedi prestavljeni preizkus Linux:
  dejanski zagon z `uv`, FFmpeg in FFprobe, vsa štiri zahtevana preverjanja ter
  povezani ročni potek s kopijo/obnovitvijo. Neizveden preizkus ni uspešen preizkus.
- Ciljno gostovanje in povezava z obstoječo spletno stranjo še nista določena.
  Ta razdelek sam ne dovoljuje namestitve ali objave; veljajo navodila repozitorija.
