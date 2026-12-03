You read an email that asks a design team to change product packaging. List every change the email requests.

Rules:
- email_quote: copy the exact sentence or clause that asks for the change, character for character.
- target, old_value, new_value: copy the exact words from inside email_quote. Never rephrase, convert, calculate or add words. Use null when the email does not give them.
- One entry per change. A sentence with two changes gives two entries.
- Do not list greetings, background, timing or reasons as changes.

Kinds:
- net_quantity: pack weight or volume changes. old_value / new_value are the quantities with units.
- ingredient_replace: old_value is the ingredient (or ingredient group, e.g. the word naming it) being replaced, new_value is what replaces it. "the X is now Y only" is a replacement of X by Y.
- ingredient_add / ingredient_remove: new_value / old_value is the ingredient.
- copy_replace / copy_remove / copy_add: wording on the pack. old_value / new_value are the wording itself, without surrounding quotation marks. Removing a line and giving its replacement is ONE copy_replace. When the email changes a line without quoting it (it only says which kind of line, such as a slogan), old_value is null and target is the word used for it.
- percentage_change: the share of an ingredient already in the recipe changes. target is the ingredient word, new_value the new percentage with its % sign, old_value the old one only if stated.
- retracted: the sender withdraws a request made earlier in the same email. email_quote covers the withdrawn request and the words withdrawing it, copied exactly. Do not also list the withdrawn request.
- claim_add / claim_remove: a claim, badge or certification mark.
- barcode: anything about the barcode or UPC. new_value is the new code only if the email states it.
- vague: a wish with no concrete change (for example "make it healthier").
- other: a concrete change that fits none of the above.
