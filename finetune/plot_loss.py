"""Render the router's per-epoch losses to a PNG without opening a window."""

from matplotlib.figure import Figure
from matplotlib.ticker import MaxNLocator


def save_loss_plot(history, best_epoch, output):
    epochs = [row["epoch"] for row in history]
    training = [row["train_loss"] for row in history]
    validation = [row["val_loss"] for row in history]
    fig = Figure(figsize=(7, 4), layout="constrained")
    ax = fig.subplots()
    ax.plot(epochs, training, "o-", color="#2166ac", label="Training")
    ax.plot(epochs, validation, "s--", color="#a64b00", label="Validation")
    ax.scatter(best_epoch, validation[epochs.index(best_epoch)], s=125, facecolors="none",
               edgecolors="#333333", zorder=3, label=f"Best validation (epoch {best_epoch})")
    ax.set(title="Router fine-tuning loss", xlabel="Epoch", ylabel="Tool-call cross-entropy")
    losses = training + validation
    if min(losses) > 0 and max(losses) / min(losses) >= 10:
        ax.set_yscale("log")
        ax.set_ylabel("Tool-call cross-entropy (log scale)")
    ax.xaxis.set_major_locator(MaxNLocator(integer=True, min_n_ticks=1))
    ax.grid(axis="y", alpha=0.25)
    ax.legend()
    fig.savefig(output, dpi=160)
