# A discount of 150% produced a negative price

Someone typed 150 instead of 15 into the discount field, and `apply_discount`
returned -40.00 for an 80.00 item. A negative discount is accepted too, and raises
the price.

The README says a discount is a percentage from 0 to 100 and that anything else is
refused with `ValueError`. Discounts inside that range, including exactly 0 and
exactly 100, must keep working as they do today.

Please fix this.
