# tr_kelimeler.txt — kaynak ve lisans

- Kaynak: Hermit Dave, *FrequencyWords*, `content/2018/tr/tr_full.txt`
  (OpenSubtitles 2018 derleminden çıkarılmış Türkçe kelime frekansları).
  https://github.com/hermitdave/FrequencyWords
- Lisans: Creative Commons Attribution-ShareAlike 4.0 (CC-BY-SA 4.0).
  Bu dosya o listenin türetilmiş hâlidir ve aynı lisansla dağıtılır.
- Dönüşüm (`tools/build_wordlist.py`): `kindle_safe` + `tr_casefold`, yalnızca Türkçe/Latin harflerden
  oluşan kelimeler, aynı biçime katlanan satırların frekansları toplanır, toplam frekans ≥ 2.
- Biçim: satır başına `kelime<TAB>frekans`.
- Bilinen sınırlama: altyazı kaynaklı olduğu için Türkçe karakteri düşmüş biçimler (`simdi`, `kizil`)
  ve az sayıda OCR artığı (`lçin`) düşük frekansla listede yer alır; bu biçimler OCR düzeltmesinde
  "geçerli" sayıldığı için düzeltilmez (CLAUDE.md §4).
