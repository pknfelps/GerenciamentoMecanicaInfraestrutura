namespace Mecanica.Bdd;

public sealed class OrderScenario : IDisposable
{
    private HttpClient? http;
    private Guid? orderId;

    internal GatewayClient Gateway { get; private set; } = null!;
    internal Guid OrderId => orderId ?? throw new InvalidOperationException("O cenário ainda não abriu sua OS.");

    internal void Start(BddSettings settings, HttpClient client)
    {
        http = client;
        Gateway = new GatewayClient(settings, client);
    }

    internal async Task OpenOrderAsync(CancellationToken cancellationToken = default)
    {
        if (orderId is not null)
            throw new InvalidOperationException("O cenário já abriu sua OS.");

        orderId = await Gateway.OpenOrderAsync(cancellationToken);
    }

    public void Dispose() => http?.Dispose();
}
