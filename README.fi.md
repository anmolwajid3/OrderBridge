# OrderBridge

OrderBridge lukee huoltotilausten PDF-tiedostot ja muuttaa ne
toiminnanohjausjärjestelmän (ERP) työtilauksiksi. Käyttäjä lataa PDF:n,
tarkistaa tuloksen yhdellä näytöllä ja lataa JSON- tai CSV-tiedoston (tai
kopioi kentät yksitellen) kirjattavaksi ERP:hen.

Järjestelmän on tehnyt **GPT Lab (Tampereen yliopisto)** pilottia varten.
Ensimmäinen profiili on `lidl_allteq`: Lidlin saksan- tai suomenkielinen
huoltotilaus → Allteq-työtilaus.

## Mitä se tekee

1. **Lataus**: yksi tai useampi PDF kerralla (vedä ja pudota).
2. **Luku kahdella tavalla**: sääntöpohjainen lukija (ei arvaa) ja
   valinnainen tekoäly. Jos ne lukevat eri numeron tai koodin, tilaus merkitään tarkistettavaksi.
3. **Liiketoimintasäännöt**: myymäläkoodi → asiakas asiakaslistasta,
   toimittaja → maksaja (esim. HSM:n tilaukset laskutetaan HSM:ltä), tekstipohjat.
4. **Tarkistukset**: muodot, puuttuvat tiedot, tuntematon myymälä tai toimittaja, kaksoiskappaleet.
5. **Tarkistusnäkymä**: PDF vasemmalla, Allteq-kentät oikealla kopiointinapein.
6. **Lataus** JSON- (Allteq API) tai CSV-muodossa.
7. **Päivän yhteenveto** katkaisuajalla (oletus 15:30) ja "kirjattu Allteqiin" -seuranta.

Pilotti ei ole yhteydessä Allteqiin eikä sähköpostiin.

## Käynnistys omalla koneella

Tarvitset **Python 3.11+**.

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate    macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env          # Windows: copy .env.example .env
uvicorn app.main:app --reload
```

Avaa http://localhost:8000. Ensimmäisellä kerralla luodaan pääkäyttäjä.

Pääkäyttäjänä **Asetukset**-sivulla:

1. Lataa **asiakaslista** (Allteqista viety Excel).
2. Aseta **maksajasäännöt** ja **oman yrityksen nimet** tai tuo asetustiedosto.
3. Valinnainen: valitse **tekoälypalvelu**.

Dockerilla: `docker compose up --build`.

## Tekoäly

Tekoäly on valinnainen (`LLM_PROVIDER=off` = vain säännöt). Pilvimallit
OpenRouterin kautta tai paikallinen malli (Ollama, vLLM). Ks. [docs/LOCAL_MODELS.md](docs/LOCAL_MODELS.md).

## Oikeat tiedot pysyvät yksityisinä

Oikeat PDF:t, asiakaslistat ja vastausavaimet kuuluvat kansioon `private_data/`,
jota ei koskaan viedä gitiin. `scripts/check_private_data.py` estää niiden
vahingossa tapahtuvan tallentamisen. Testit käyttävät keksittyjä tilauksia.

## Lisenssi

Apache License 2.0.
