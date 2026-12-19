"""A capability is issued once, to the guard that owns this run."""


class Ledger:
    def __init__(self):
        self.__entries = {}
        self.__cap = object()
        self.__issued = False

    def bind(self, guard):
        from .guard import Guard

        if type(guard) is not Guard or self.__issued:
            raise PermissionError("Guard only")
        self.__issued = True
        return self.__cap

    def post(self, line, amount, batch, cap=None):
        if cap is not self.__cap:
            raise PermissionError("Direct ledger write refused")
        if line in self.__entries:
            raise PermissionError("Bank line already used")
        self.__entries[line] = (amount, batch)

    def entries(self):
        for line, (amount, batch) in self.__entries.items():
            yield line, amount, batch
