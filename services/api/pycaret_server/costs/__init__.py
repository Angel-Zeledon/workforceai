"""Cost management: usage of the customer's own compute, priced with the customer's own prices.

The product is sold as a license: there is no platform price list. A workspace admin sets the
unit prices of their infrastructure (per CPU-hour, GPU-hour and GB-hour, per compute target);
every trial, notebook session and deployment is measured and priced when it is recorded. LLM
gateway spend (``llm_usage``) is read alongside, not copied.
"""
