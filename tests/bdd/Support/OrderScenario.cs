namespace Mecanica.Bdd;

public sealed class OrderScenario : IDisposable
{
    private readonly EffectWait wait = new();
    private Guid? orderId;

    internal HttpClient Http { get; private set; } = null!;
    internal GatewayClient Gateway { get; private set; } = null!;
    internal Guid OrderId => orderId ?? throw new InvalidOperationException("O cenário ainda não abriu sua OS.");

    internal void Start(BddSettings settings, HttpClient client)
    {
        client.BaseAddress = settings.Gateway;
        Http = client;
        Gateway = new GatewayClient(settings, client);
    }

    internal async Task OpenOrderAsync(CancellationToken cancellationToken = default)
    {
        if (orderId is not null)
            throw new InvalidOperationException("O cenário já abriu sua OS.");

        orderId = await Gateway.OpenOrderAsync(cancellationToken);
        TestContext.Out.WriteLine($"order_id={OrderId:D} | OS aberta");
    }

    internal async Task WaitForStatusAsync(string status, GatewayProfile profile)
    {
        var observed = await wait.UntilAsync(OrderId, status,
            token => Gateway.ReadStatusAsync(OrderId, profile, token),
            current => current == status, current => current);
        TestContext.Out.WriteLine($"order_id={OrderId:D} | status={observed}");
    }

    public void Dispose() => Http?.Dispose();
}
