/* One "instruction" of a table-driven engine. Words are sixteen 2-bit digits,
   one per byte. Everything it computes is in the table t. */
void toy(const unsigned char *a, const unsigned char *b, unsigned char *out,
         const unsigned char *t)
{
    unsigned state = 0;
    for (int i = 0; i < 16; i++) {
        unsigned char cell = t[state << 4 | a[i] << 2 | b[i]];
        out[i] = cell & 3;
        state = cell >> 2;
    }
}
