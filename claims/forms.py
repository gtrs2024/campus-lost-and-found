from django import forms

from items.forms import find_leak

from .models import Claim


class ClaimForm(forms.ModelForm):
    class Meta:
        model = Claim
        fields = ["answer", "last_seen"]
        labels = {
            "answer": "Describe something only the owner would know",
            "last_seen": "Where and when did you last have it?",
        }
        help_texts = {
            "answer": (
                "For example marks, damage, a name, the brand or size, or what was with it. "
                "What the caption already says doesn't count as proof."
            ),
            "last_seen": "Be as exact as you can: the place, the day and the time.",
        }
        widgets = {
            "answer": forms.Textarea(attrs={"rows": 4}),
            "last_seen": forms.Textarea(attrs={"rows": 2}),
        }


class StaffTextForm(forms.Form):
    """For text staff write to a claimant. It must not give away the secret."""

    def __init__(self, *args, item, **kwargs):
        super().__init__(*args, **kwargs)
        self.item = item

    def refuse_leak(self, text):
        leak = find_leak(self.item.private_details.text, text)
        if leak:
            raise forms.ValidationError(
                f"“{leak}” is one of the private details, so the claimant must not read it from you."
            )
        return text


class DecisionForm(StaffTextForm):
    decision = forms.ChoiceField(choices=[("approve", "Approve"), ("reject", "Reject")])
    reason = forms.CharField(
        label="Reason",
        max_length=300,
        widget=forms.Textarea(attrs={"rows": 2}),
        help_text="The claimant can read this. Don't hint at what the right answer is.",
    )

    def clean_reason(self):
        return self.refuse_leak(self.cleaned_data["reason"])


class CodeForm(forms.Form):
    code = forms.RegexField(
        r"^\d{6}$",
        label="Code from the claimant",
        error_messages={"invalid": "The code is 6 digits."},
        widget=forms.TextInput(
            attrs={"inputmode": "numeric", "autocomplete": "off", "maxlength": 6}
        ),
    )


class MessageForm(StaffTextForm):
    text = forms.CharField(
        label="Message",
        max_length=1000,
        widget=forms.TextInput(attrs={"autocomplete": "off", "placeholder": "Type a message"}),
    )

    def __init__(self, *args, side, **kwargs):
        super().__init__(*args, **kwargs)
        self.side = side

    def clean_text(self):
        text = self.cleaned_data["text"]
        return self.refuse_leak(text) if self.side == "staff" else text
