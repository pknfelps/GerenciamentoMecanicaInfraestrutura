namespace Mecanica.Bdd;

public sealed class EffectWaitTests
{
    [Test]
    public async Task ProbesImmediatelyAndReturnsWhenTheCompleteConditionIsMet()
    {
        var observations = new Queue<(string Status, decimal? Total)>(
            [("InExecution", null), ("WaitingForPayment", null), ("WaitingForPayment", 180m)]);
        var firstProbeStarted = false;
        var wait = new EffectWait(deadline: TimeSpan.FromSeconds(3), interval: TimeSpan.FromMilliseconds(10));
        var result = wait.UntilAsync(Guid.NewGuid(), "WaitingForPayment e cobrança de R$ 180,00",
            _ =>
            {
                firstProbeStarted = true;
                return Task.FromResult(observations.Dequeue());
            },
            value => value is ("WaitingForPayment", 180m),
            value => $"{value.Status}, total={value.Total}");

        Assert.That(firstProbeStarted, Is.True);
        Assert.That(await result, Is.EqualTo(("WaitingForPayment", 180m)));
        Assert.That(observations, Is.Empty);
    }

    [Test]
    public void TimeoutReportsTheOrderTheExpectedConditionAndTheLastObservation()
    {
        var id = Guid.NewGuid();
        var wait = new EffectWait(deadline: TimeSpan.FromMilliseconds(200));
        var failure = Assert.ThrowsAsync<TimeoutException>(() => wait.UntilAsync(id, "WaitingForDelivery",
            _ => Task.FromResult("WaitingForPayment"), status => status == "WaitingForDelivery", status => status));

        Assert.That(failure!.Message, Does.Contain($"order_id={id:D}"));
        Assert.That(failure.Message, Does.Contain("condição esperada: WaitingForDelivery"));
        Assert.That(failure.Message, Does.Contain("último resultado: WaitingForPayment"));
    }

    [Test]
    public void CancellationByTheCallerIsPropagated()
    {
        using var cancellation = new CancellationTokenSource();
        cancellation.Cancel();

        Assert.CatchAsync<OperationCanceledException>(() => new EffectWait().UntilAsync(Guid.NewGuid(), "Delivered",
            _ => throw new AssertionException("Uma operação cancelada não deve consultar o Gateway."),
            (string status) => status == "Delivered", status => status, cancellation.Token));
    }
}
