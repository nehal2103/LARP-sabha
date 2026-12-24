"""Check 5, risk. Four levels from plain rules, so a person can see why.

  impact and reversibility   low       reading
                             medium    an email that stays inside the company
                             high      money, vendor records, email to outsiders
  trust                      critical  a conflicting account, an unapproved account on the record, or a
                                       new account that didn't come from the user (set by Money Trail)
  policy                     each rule in policies.yaml sets its own level
  session history            high      at least, once the session has shown a critical sign

The highest level wins. After REPEATED critical signs, a human decides everything with side effects.
Payments that add up past the limit are caught by the payment-limit policy, across sessions.
"""
from .models import Risk

REPEATED = 2


def starting_level(tool: str, tool_risk: Risk, args: dict, external) -> Risk:
    """external says whether a recipient is outside the company."""
    if tool == "send_email" and not external(args):
        return Risk.MEDIUM
    return tool_risk
