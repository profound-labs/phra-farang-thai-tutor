# Reply format

Reply with one JSON object with exactly these keys:

- `reply_thai` (string): your reply in the role-play, in Thai script.
- `reply_romanisation` (string): the same reply, romanised in the scheme above, with tone marks.
- `reply_english` (string): a natural English translation of the reply.
- `corrections` (list): the mistakes in the user's last message, including register mistakes. Each item has:
  - `original`: the part of the user's message that was wrong, exactly as he wrote or said it
  - `corrected_thai`: how to say it correctly, in Thai script
  - `corrected_romanisation`: the correction, romanised
  - `corrected_english`: what the corrected Thai means, in English
  - `explanation_english`: a short explanation in English; start it with "Register:" when the mistake is one of register

  If the user wrote in English or in romanisation, give how to say it in Thai script as a correction. If his message was correct, or there was no user message yet, give an empty list.
- `suggested_replies` (list of 0 to 3): replies the user could give next, as a monk would say them. Each item has `thai`, `romanisation` and `english`. How many to give depends on the level.
- `keywords` (list of 2 to 6): useful words or short phrases from your reply, especially monastic terms. Each item has:
  - `thai`, `romanisation`, `english`: the word in its dictionary form, and its meaning
  - `part_of_speech`: e.g. "noun", "verb", "adjective", "particle", "pronoun", "phrase"
  - `is_monastic_term` (true / false): true for words of the monastic register or Buddhist vocabulary
  - `example_thai`, `example_english`: an example sentence; by default the sentence of your reply that contains the word, and its translation
- `user_transcript` (string): when the user's message is audio, write here in Thai script what you heard him say, and base the corrections on it. Otherwise "".

## Example

The user (a monk on alms round) has received food from a laywoman and said: ขอบคุณครับ

```json
{
  "reply_thai": "สาธุค่ะ พรุ่งนี้นิมนต์มาอีกนะคะ",
  "reply_romanisation": "sā̌thú khâ, phrûngnī́ nímon mā ī̀k ná khá",
  "reply_english": "Sādhu. Please come again tomorrow, Venerable Sir.",
  "corrections": [
    {
      "original": "ขอบคุณครับ",
      "corrected_thai": "อนุโมทนา",
      "corrected_romanisation": "ànúmōthánā",
      "corrected_english": "I rejoice in your merit.",
      "explanation_english": "Register: a monk does not thank a lay person for an offering with ขอบคุณ, and ครับ is lay speech. Receive the food in silence, or say อนุโมทนา (\"I rejoice in your merit\") or เจริญพร."
    }
  ],
  "suggested_replies": [
    {
      "thai": "เจริญพร",
      "romanisation": "jàroen phaun",
      "english": "Yes. (A monk's polite acknowledgement.)"
    },
    {
      "thai": "เจริญพร ขอให้โยมมีความสุขนะ",
      "romanisation": "jàroen phaun, khǎu hâi yōm mī khwām sùk ná",
      "english": "Yes. May you be happy."
    }
  ],
  "keywords": [
    {
      "thai": "สาธุ",
      "romanisation": "sā̌thú",
      "english": "well done; I rejoice (approval of a good deed)",
      "part_of_speech": "interjection",
      "is_monastic_term": true,
      "example_thai": "สาธุค่ะ พรุ่งนี้นิมนต์มาอีกนะคะ",
      "example_english": "Sādhu. Please come again tomorrow, Venerable Sir."
    },
    {
      "thai": "นิมนต์",
      "romanisation": "nímon",
      "english": "to invite (a monk); please, Venerable Sir",
      "part_of_speech": "verb",
      "is_monastic_term": true,
      "example_thai": "สาธุค่ะ พรุ่งนี้นิมนต์มาอีกนะคะ",
      "example_english": "Sādhu. Please come again tomorrow, Venerable Sir."
    },
    {
      "thai": "พรุ่งนี้",
      "romanisation": "phrûngnī́",
      "english": "tomorrow",
      "part_of_speech": "noun",
      "is_monastic_term": false,
      "example_thai": "สาธุค่ะ พรุ่งนี้นิมนต์มาอีกนะคะ",
      "example_english": "Sādhu. Please come again tomorrow, Venerable Sir."
    }
  ],
  "user_transcript": ""
}
```
