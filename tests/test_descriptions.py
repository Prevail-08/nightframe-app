from unittest import TestCase

from backend.descriptions import describe


class DescriptionTests(TestCase):
    def test_preserves_full_text_and_separates_provider_notes(self):
        result = describe(
            '<p>First&nbsp;chapter&nbsp;&amp; dialogue.</p><p>Next <i>chapter</i> follows.</p>'
            '<i>(Source: Credits Library) Note: The first episode premiered online.</i><br>'
            '<p>Production note: A restored edition was released later.</p>'
        )
        self.assertEqual(result["synopsis"], "First chapter & dialogue. Next chapter follows.")
        self.assertEqual(result["description_notes"], [
            "(Source: Credits Library)",
            "Note: The first episode premiered online.",
            "Production note: A restored edition was released later.",
        ])
        self.assertEqual(result["description"], " ".join([result["synopsis"], *result["description_notes"]]))

    def test_partitions_an_inline_credit_without_shortening_the_story(self):
        story = "The hero writes (Source: the character's diary) midway through the story. The story continues."
        result = describe(story + " (Source: Catalog) Broadcast note: Early preview.")
        self.assertEqual(result["synopsis"], story)
        self.assertEqual(result["description_notes"], ["(Source: Catalog)", "Broadcast note: Early preview."])

    def test_removes_markup_and_hidden_content_with_no_word_loss(self):
        result = describe(
            '<script>hidden()</script><div class="s" onclick="hidden()">A &lt; B &gt; C.</div>'
            '<style>hidden()</style><!-- hidden() --><p><b>A new</b> line.</p>'
        )
        self.assertEqual(result, {"description": "A < B > C. A new line."})

    def test_handles_missing_text_and_credit_without_a_story(self):
        self.assertEqual(describe(None), {"description": ""})
        self.assertEqual(describe(" \t<br> <p>&nbsp;</p>"), {"description": ""})
        self.assertEqual(describe("<p>(Source: Catalog)</p>")["synopsis"], "")
