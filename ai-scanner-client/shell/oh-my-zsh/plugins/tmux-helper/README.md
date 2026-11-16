# tmux-helper

Oh My Zsh-plugin met `tm` als korte ingang voor tmux. De plugin start geen
sessies bij het openen van een shell. Werkt naast de ingebouwde `tmux`-plugin.

## Installatie

Voer vanuit de projectmap uit:

```zsh
mkdir -p "${ZSH_CUSTOM:-$HOME/.oh-my-zsh/custom}/plugins/tmux-helper"
cp shell/oh-my-zsh/plugins/tmux-helper/{tmux-helper.plugin.zsh,_tm,README.md} \
  "${ZSH_CUSTOM:-$HOME/.oh-my-zsh/custom}/plugins/tmux-helper/"
```

Voeg `tmux-helper` toe aan de bestaande pluginlijst in `~/.zshrc`, vóór
`source $ZSH/oh-my-zsh.sh`, bijvoorbeeld `plugins=(git tmux-helper)`.
Open daarna een nieuwe terminal of voer `exec zsh` uit.
Oh My Zsh beheert `fpath` en `compinit`; handmatig sourcen is niet nodig.

## Gebruik

```zsh
tm help
tm new scanner
tm attach scanner
tm list
```

Gebruik `tm <Tab>` voor acties en `tm attach <Tab>`, `tm switch <Tab>`
of `tm kill <Tab>` voor bestaande sessies. `kill` stopt de gekozen sessie,
inclusief de processen daarin. Sessienamen worden exact gematcht.
`switch` en `rename` werken op de huidige tmux-client/sessie.
Met `tm detach` verlaat je de huidige tmux-client; de sessie en processen blijven
draaien. Met `tm attach SESSIENAAM` keer je terug.

`tm raw <Tab>` gebruikt de standaard Zsh-completion voor alle tmux-opdrachten,
opties en doelen, bijvoorbeeld `tm raw split-window -h`.
Zonder draaiende tmux-server blijft de lijst met sessies leeg.
