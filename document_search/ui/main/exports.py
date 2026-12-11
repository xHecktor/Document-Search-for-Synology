"""Explicit compatibility exports at the composition root, never controller inputs."""

def forward(owner,method):
    def call(self,*args,**kwargs):
        return getattr(getattr(self,owner),method)(*args,**kwargs)
    call.__name__=method
    return call


def callback(owner, method):
    """A named action input that honors replacement of a public entry point."""
    return lambda *args, **kwargs: getattr(owner, method)(*args, **kwargs)
