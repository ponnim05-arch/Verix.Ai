"""Is this one invoice genuine, or was it changed after it was made?

Every check looks at the ORIGINAL upload while the job still has it, says what it found and where, and never compares the
invoice with a "good copy". `run.analyse` runs the checks, `fusion.decide` turns their findings into one of four verdicts by
fixed, printed rules. The file is deleted afterwards as before: only the report and a few small evidence pictures are kept,
encrypted.

What this cannot do: an invoice that was typed from scratch with the right fonts and correct sums leaves no trace of
editing. Only a signature or an official register can expose that, so "Likely genuine" means "no sign of tampering found",
never "issued by this company".
"""
