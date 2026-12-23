"""Questions a shopkeeper may ask, with words the right passage must contain. TUNING and SECOND shaped the search (SECOND was held
out at first: 8 of 10 found). FRESH was written afterwards and never used for tuning. OUTSIDE has no answer in the documents."""

TUNING = [
    ("What is the turnover limit for GST registration for a goods seller?", ("forty lakh", "₹40 lakh")),
    ("Who can use the composition scheme?", ("composition",)),
    ("What must be written on a tax invoice?", ("Goods and Services Tax Identification Number of the supplier",)),
    ("When is an e-way bill needed?", ("fifty thousand rupees",)),
    ("What is the due date of GSTR-3B?", ("20th",)),
    ("What is the due date of GSTR-1?", ("11th",)),
    ("When did the new GST rates start?", ("22nd September",)),
    ("Can I claim input tax credit without an invoice?", ("in possession of a tax invoice",)),
    ("Can I claim credit on food and drinks for staff?", ("food and beverages",)),
    ("What is the late fee for not filing a return?", ("one hundred rupees",)),
    ("How long must I keep my account books?", ("seventy-two months",)),
    ("When can I issue a credit note?", ("credit note",)),
    ("What is the interest rate on late GST payment?", ("eighteen per cent",)),
    ("What is the 40% GST rate for?", ("40%",)),
    ("Who can file quarterly returns with monthly payment?", ("5 Crore", "₹5 crore")),
    ("I sold goods before 22 September but the bill came later. Which rate applies?", ("time of supply",)),
    ("What is a bill of supply?", ("bill of supply",)),
    ("Is discount included in the value of supply?", ("discount",)),
    ("Do I have to file GSTR-3B if I had no sales?", ("Nil", "even if", "no business")),
    ("What is the last date to take credit on an invoice?", ("thirtieth day of November",)),
]
SECOND = [
    ("Which form do composition dealers file every quarter?", ("CMP-08",)),
    ("Do I need registration if I sell to other states?", ("inter-State",)),
    ("Can I get credit for buying a car for my business?", ("motor vehicles",)),
    ("What are IGST, CGST and SGST?", ("IGST",)),
    ("Is there a change in the registration threshold after the new rates?", ("no change in threshold",)),
    ("What details go in a debit or credit note?", ("nature of the document",)),
    ("When should a service provider issue an invoice?", ("before or after the provision of service",)),
    ("Can I file a nil return by SMS?", ("SMS",)),
    ("What happens to credit already taken when a rate goes down?", ("credit",)),
    ("Can a composition dealer collect tax from customers?", ("shall not collect any tax",)),
]
OUTSIDE = [
    "What is the capital of France?", "How do I cook biryani?", "What is my income tax slab?", "How much is a train ticket to Chennai?",
    "Who won the cricket match yesterday?", "How do I get a home loan?", "What is the minimum wage in Tamil Nadu?",
    "How do I reset my email password?", "What is the customs duty on imported cars in Dubai?", "Tell me a joke",
]
FRESH = [
    ("Is GST registration needed to sell only exempt goods?", ("not liable to tax or wholly exempt",)),
    ("How many days do I have to apply for registration?", ("within thirty days",)),
    ("What rate does a small trader pay under composition?", ("per cent",)),
    ("Do I need HSN code on the invoice?", ("Harmonised System of Nomenclature",)),
    ("By when must I issue a tax invoice for goods?", ("before or at the time of", "removal of goods")),
    ("How long is an e-way bill valid?", ("200 km", "Upto 200", "valid")),
    ("Can I change a GSTR-3B after filing it?", ("cannot be revised", "revise", "no option", "not be")),
    ("Can I give credit to customers for a rate cut on old stock?", ("rate",)),
    ("Is GST charged on life insurance?", ("insurance",)),
    ("What happens if I do not pay the supplier within 180 days?", ("one hundred and eighty days",)),
]
