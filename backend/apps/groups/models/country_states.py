from django.db import models


def normalize_state_name(country_name: str, state_name: str) -> str:
    if country_name.casefold() == "australia" and state_name.casefold() in {"new south wales", "nsw"}:
        return "NSW"
    return state_name


class CountryStates(models.Model):
    country = models.ForeignKey('Countries', on_delete=models.PROTECT)
    state_name = models.CharField(max_length=255)

    class Meta:
        db_table = 'country_states'
        constraints = [
            models.UniqueConstraint(fields=['country', 'state_name'], name='unique_state_per_country')
        ]

    def __str__(self):
        return f"{self.state_name}, {self.country.country_name}"
