"""The v1 bank: EVEN_BANK and ODD_BANK as synchronous memories. Owner: DV.

Written from the theory of operation's "The v1 bank" and interfaces.md
([TOP-IF-2], [TOP-IF-3], [TOP-IF-13] item 2). The bank is outside the unit
and outside the model, as on the RTL; one loop drives both (unit testplan,
"The reference model's interface"):

    for each cycle t:
        cin.bank_rd_data = bank.data_out()      # from the request sampled at the end of t-1
        out = model.step(cin)
        bank.edge(out)                          # write first, then sample the read

This is the minimum #114's harness needs. #115 owns its unit test
(`test_bank_model`) and anything it adds.

Lane masks (#119): a column also keeps the lane marks of the store that
wrote it (0 for a preloaded column), and `mask_out()` gives the marks of
`data_out()`, which the harness passes to the model: "a bank store keeps
the marks with the column" (system testplan, VER-2).
"""


class Bank:
    def __init__(self):
        self.cols = {}            # (sel, row, col) -> 256-bit int
        self.marks = {}           # (sel, row, col) -> lane marks of the store that wrote it (#119)
        self._out = None
        self._mask = 0

    def preload(self, sel, row, col, value):
        """The testbench writes a column directly (not through the unit)."""
        self.cols[(sel, row, col)] = int(value)
        self.marks.pop((sel, row, col), None)

    def column(self, sel, row, col):
        return self.cols.get((sel, row, col))

    def column_mask(self, sel, row, col):
        return self.marks.get((sel, row, col), 0)

    def data_out(self):
        """bank_rd_data in this cycle: the column sampled at the end of the
        cycle before ([TOP-IF-2]), or None if nothing was requested."""
        return self._out

    def mask_out(self):
        """The lane marks of data_out() (#119)."""
        return self._mask

    def edge(self, out):
        """The rising edge at the end of a cycle, given the unit's CycleOut:
        the store first, then the read sampled, so a read on the store's
        edge returns the stored data ([TOP-IF-3]). A store up to and
        including the first reset cycle is ignored ([TOP-IF-13] item 2)."""
        wr = out.bank_wr if out.defined else None
        if wr is not None:
            self.cols[(wr.sel, wr.row, wr.col)] = wr.data
            self.marks[(wr.sel, wr.row, wr.col)] = wr.mask
        rd = out.bank_rd
        if rd is None:
            self._out = None
            self._mask = 0
            return
        key = (rd.sel, rd.row, rd.col)
        if key not in self.cols:
            raise KeyError(f"bank read of a column the test never loaded: sel {rd.sel}, "
                           f"row {rd.row}, col {rd.col}")
        self._out = self.cols[key]
        self._mask = self.marks.get(key, 0)
